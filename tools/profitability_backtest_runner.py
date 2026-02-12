from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _read_symbols_csv(path: Path) -> list[str]:
    with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        rd = csv.DictReader(f)
        headers = [str(h or "").strip() for h in (rd.fieldnames or [])]
        sym_col = ""
        for k in headers:
            if k.lower() == "symbol":
                sym_col = k
                break
        if not sym_col:
            sym_col = headers[0] if headers else "Symbol"
        syms: list[str] = []
        for r in rd:
            s = str((r or {}).get(sym_col, "") or "").strip()
            if s:
                syms.append(s)
    return syms


def _write_symbols_csv(path: Path, symbols: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["Symbol"])
        wr.writeheader()
        for s in symbols:
            wr.writerow({"Symbol": s})


def _percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    xs = sorted(vals)
    if len(xs) == 1:
        return float(xs[0])
    p = min(100.0, max(0.0, float(p)))
    k = (len(xs) - 1) * (p / 100.0)
    f = int(k)
    c = min(len(xs) - 1, f + 1)
    if f == c:
        return float(xs[f])
    d0 = xs[f] * (c - k)
    d1 = xs[c] * (k - f)
    return float(d0 + d1)


def _latest_bundle(backtest_dir: Path) -> Path | None:
    if not backtest_dir.exists():
        return None
    bundles = sorted(backtest_dir.glob("bundle_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return bundles[0] if bundles else None


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8", errors="ignore"))


def _load_json_safe(path: Path) -> dict:
    try:
        if not path.exists():
            return {}
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore") or "{}")
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class Scenario:
    name: str
    days: int
    mode: str
    fast: int
    slow: int
    fee_add_bps: float
    slip_add_bps: float
    end_offset_days: int = 0
    segment_parent: str = ""
    segment_window: str = ""
    signal_confirm_bars: int = 1
    chop_window_bars: int = 48
    chop_ratio_max: float = 1.0
    vol_window_bars: int = 48
    vol_min_bps: float = 0.0
    trend_z_window_bars: int = 48
    trend_z_min: float = 0.0
    ema_spread_min_bps: float = 0.0
    trend_filter_enabled: bool = False
    trend_strength_min_bps: float = 0.0
    trend_price_below_slow_min_bps: float = 0.0


def _make_scenarios(
    days_list: list[int],
    modes: list[str],
    include_stress: bool,
    fast_slow_pairs: list[tuple[int, int]],
) -> list[Scenario]:
    bases: list[tuple[int, int, int]] = []
    pairs = fast_slow_pairs or [(24, 72), (48, 144)]
    for days in days_list:
        for fast, slow in pairs:
            bases.append((int(days), int(fast), int(slow)))
    out: list[Scenario] = []
    for days, fast, slow in bases:
        for mode in modes:
            out.append(
                Scenario(
                    name=f"base_{days}d_{mode}_{fast}_{slow}",
                    days=days,
                    mode=mode,
                    fast=fast,
                    slow=slow,
                    fee_add_bps=0.0,
                    slip_add_bps=0.0,
                )
            )
            if include_stress:
                out.append(
                    Scenario(
                        name=f"stress_{days}d_{mode}_{fast}_{slow}_fee10_slip10",
                        days=days,
                        mode=mode,
                        fast=fast,
                        slow=slow,
                        fee_add_bps=10.0,
                        slip_add_bps=10.0,
                    )
                )
    return out


def _run_backtest(
    python_bin: str,
    repo_root: Path,
    output_dir: Path,
    symbols_csv: Path,
    scenario: Scenario,
    stop_bps_sim: float,
    interval: str,
    min_hold_hours: int,
    binance_offline: bool,
) -> tuple[int, Path | None]:
    backtest_dir = output_dir / "backtests" / f"trend_directional_perp_{int(scenario.days)}d_dynamic"
    pre_bundle = _latest_bundle(backtest_dir)
    cmd = [
        python_bin,
        "-m",
        "tools.trend_directional_perp_backtest",
        "--symbols-csv",
        str(symbols_csv),
        "--days",
        str(int(scenario.days)),
        "--end-offset-days",
        str(int(scenario.end_offset_days or 0)),
        "--interval",
        str(interval),
        "--mode",
        str(scenario.mode),
        "--execution-mode",
        "dynamic",
        "--output-dir",
        str(output_dir),
        "--fee-bps-add",
        str(float(scenario.fee_add_bps)),
        "--slippage-bps-add",
        str(float(scenario.slip_add_bps)),
        "--fast-window",
        str(int(scenario.fast)),
        "--slow-window",
        str(int(scenario.slow)),
        "--min-hold-hours",
        str(int(min_hold_hours)),
        "--stop-bps-sim",
        str(float(stop_bps_sim)),
    ]
    if int(scenario.signal_confirm_bars or 1) > 1:
        cmd.extend(["--signal-confirm-bars", str(int(scenario.signal_confirm_bars))])
    if float(scenario.chop_ratio_max or 1.0) < 1.0:
        cmd.extend(["--chop-ratio-max", str(float(scenario.chop_ratio_max))])
        cmd.extend(["--chop-window-bars", str(int(scenario.chop_window_bars or 48))])
    if float(scenario.vol_min_bps or 0.0) > 0:
        cmd.extend(["--vol-min-bps", str(float(scenario.vol_min_bps))])
        cmd.extend(["--vol-window-bars", str(int(scenario.vol_window_bars or 48))])
    if float(scenario.trend_z_min or 0.0) > 0:
        cmd.extend(["--trend-z-min", str(float(scenario.trend_z_min))])
        cmd.extend(["--trend-z-window-bars", str(int(scenario.trend_z_window_bars or 48))])
    if float(scenario.ema_spread_min_bps or 0.0) > 0:
        cmd.extend(["--ema-spread-min-bps", str(float(scenario.ema_spread_min_bps))])
    if bool(scenario.trend_filter_enabled):
        cmd.append("--trend-filter-enabled")
    if bool(scenario.trend_filter_enabled) and float(scenario.trend_strength_min_bps or 0.0) > 0:
        cmd.extend(["--trend-strength-min-bps", str(float(scenario.trend_strength_min_bps))])
    if bool(scenario.trend_filter_enabled) and float(scenario.trend_price_below_slow_min_bps or 0.0) > 0:
        cmd.extend(["--trend-price-below-slow-min-bps", str(float(scenario.trend_price_below_slow_min_bps))])
    env = os.environ.copy()
    if bool(binance_offline):
        env["BINANCE_OFFLINE"] = "1"
    p = subprocess.run(cmd, cwd=str(repo_root), capture_output=True, text=True, env=env)
    if int(p.returncode) != 0:
        logs_dir = output_dir / "backtests" / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        tag = f"{scenario.name}_{_utc_ms()}"
        (logs_dir / f"{tag}.stdout.txt").write_text(str(p.stdout or ""), encoding="utf-8", errors="ignore")
        (logs_dir / f"{tag}.stderr.txt").write_text(str(p.stderr or ""), encoding="utf-8", errors="ignore")
        return int(p.returncode), None
    post_bundle = _latest_bundle(backtest_dir)
    if post_bundle is None:
        return int(p.returncode), None
    if pre_bundle is not None:
        try:
            if post_bundle.resolve() == pre_bundle.resolve():
                return int(p.returncode), None
        except Exception:
            pass
    return int(p.returncode), post_bundle


def _summarize_bundle(bundle: dict) -> dict:
    summaries = bundle.get("summaries", []) if isinstance(bundle, dict) else []
    returns: list[float] = []
    for s in summaries:
        if not isinstance(s, dict):
            continue
        for k in ["Net ReturnPct", "Net Return Pct", "net_return_pct"]:
            if k in s:
                try:
                    returns.append(float(s.get(k, 0.0) or 0.0))
                except Exception:
                    pass
                break
    agg = {
        "symbols": int(bundle.get("aggregate", {}).get("symbols", 0) or 0),
        "p10_return_pct": _percentile(returns, 10.0),
        "p50_return_pct": _percentile(returns, 50.0),
        "p90_return_pct": _percentile(returns, 90.0),
        "min_return_pct": min(returns) if returns else 0.0,
        "max_return_pct": max(returns) if returns else 0.0,
        "mean_return_pct": (sum(returns) / len(returns)) if returns else 0.0,
    }
    return {"aggregate": agg, "n": len(returns)}


def _render_markdown(results: list[dict], config: dict) -> str:
    lines: list[str] = []
    lines.append("# 盈利性可行性回测报告（方向性 perp）")
    lines.append("")
    lines.append("## 配置")
    lines.append("")
    for k in ["symbols_csv", "symbols_used", "stop_bps_sim", "interval", "generated_at_utc_ms"]:
        lines.append(f"- {k}: {config.get(k)}")
    lines.append("")
    lines.append("## 结果汇总")
    lines.append("")
    lines.append("- 说明：bundle 内的 Net ReturnPct 是小数（例如 0.10 = 10%），本表按百分比展示。")
    lines.append("")
    lines.append("| 场景 | 天数 | 模式 | fast/slow | 费用加成(bps) | 滑点加成(bps) | p50回报(%) | p10回报(%) | p90回报(%) | symbols | bundle |")
    lines.append("|---|---:|---|---|---:|---:|---:|---:|---:|---:|---|")
    for r in results:
        sc = r.get("scenario", {})
        summ = r.get("summary", {}).get("aggregate", {})
        p50 = float(summ.get("p50_return_pct", 0.0) or 0.0) * 100.0
        p10 = float(summ.get("p10_return_pct", 0.0) or 0.0) * 100.0
        p90 = float(summ.get("p90_return_pct", 0.0) or 0.0) * 100.0
        lines.append(
            f"| {sc.get('name')} | {sc.get('days')} | {sc.get('mode')} | {sc.get('fast')}/{sc.get('slow')} | {sc.get('fee_add_bps')} | {sc.get('slip_add_bps')} | {p50:.2f} | {p10:.2f} | {p90:.2f} | {summ.get('symbols',0)} | {r.get('bundle_path','')} |"
        )
    lines.append("")
    lines.append("## 判定建议")
    lines.append("")
    lines.append("- GO（可进入 testnet）的最低条件：核心场景（base）p50回报% > 0，且成本压力场景（stress）不从明显正变明显负。")
    if bool(config.get("segmented_90d_enabled")):
        lines.append("- 建议补充 90d 分段稳健性（3×30d）：同一组参数在每个 30d 窗口的 p50 回报% 仍为正（base 与 stress 分别判定）。")
    lines.append("- 若 NO-GO：只允许在 STOP_BPS 300/350/400 与 fast/slow 两组之间做有限轮次调参；两轮仍 NO-GO 则建议调整方向（例如 long_short 或更换策略族）。")
    lines.append("")

    acc = config.get("acceptance_eval") if isinstance(config.get("acceptance_eval"), dict) else {}
    if acc:
        lines.append("## GO/NO-GO（程序化判定）")
        lines.append("")
        lines.append(f"- acceptance: {acc.get('acceptance','')}")
        lines.append(f"- ok: {acc.get('ok')}")
        if acc.get("reasons"):
            lines.append("- reasons:")
            for r in acc.get("reasons") or []:
                lines.append(f"  - {r}")
        lines.append("")
        lines.append("| 场景 | 组别 | ok | p50(%) | p10(%) | 分段稳健 |")
        lines.append("|---|---|---|---:|---:|---|")
        for name, it in sorted((acc.get("scenarios") or {}).items(), key=lambda x: x[0]):
            if not isinstance(it, dict):
                continue
            lines.append(
                f"| {name} | {it.get('kind','')} | {it.get('ok')} | {float(it.get('p50_pct',0.0) or 0.0):.2f} | {float(it.get('p10_pct',0.0) or 0.0):.2f} | {it.get('segmented_pass','')} |"
            )
        lines.append("")

    if bool(config.get("segmented_90d_enabled")):
        win_days = int(config.get("segmented_90d_window_days") or 30)
        win_cnt = int(config.get("segmented_90d_count") or 3)
        lines.append("## 90d 分段稳健性（3×30d）")
        lines.append("")
        lines.append(f"- 口径：对每个 90d 场景，拆成 {win_cnt} 个连续窗口（每个 {win_days} 天），分别回测并观察 p50/p10。")
        lines.append("- 判定建议：每个窗口 p50 回报% > 0 视为“该窗口为正”；全部窗口为正视为“分段稳健”。")
        lines.append("")
        seg_rows = [r for r in results if (r.get("scenario", {}) or {}).get("segment_parent")]
        seg_rows.sort(key=lambda r: (str((r.get("scenario", {}) or {}).get("segment_parent")), int((r.get("scenario", {}) or {}).get("end_offset_days", 0) or 0)))
        by_parent: dict[str, list[tuple[float, float]]] = {}
        for r in seg_rows:
            sc = r.get("scenario", {}) or {}
            parent = str(sc.get("segment_parent") or "")
            if not parent:
                continue
            summ = (r.get("summary", {}) or {}).get("aggregate", {}) or {}
            p50 = float(summ.get("p50_return_pct", 0.0) or 0.0) * 100.0
            p10 = float(summ.get("p10_return_pct", 0.0) or 0.0) * 100.0
            by_parent.setdefault(parent, []).append((p50, p10))
        if by_parent:
            lines.append("| 90d父场景 | 分段稳健 | 最差p50(%) | 最差p10(%) |")
            lines.append("|---|---|---:|---:|")
            for parent in sorted(by_parent.keys()):
                xs = by_parent.get(parent, [])
                ok = (len(xs) >= int(win_cnt)) and all(p50 > 0.0 for p50, _ in xs[: int(win_cnt)])
                worst_p50 = min((p50 for p50, _ in xs), default=0.0)
                worst_p10 = min((p10 for _, p10 in xs), default=0.0)
                lines.append(f"| {parent} | {'PASS' if ok else 'FAIL'} | {worst_p50:.2f} | {worst_p10:.2f} |")
            lines.append("")
        lines.append("| 90d父场景 | 窗口 | end_offset_days | p50回报(%) | p10回报(%) | symbols | bundle |")
        lines.append("|---|---|---:|---:|---:|---:|---|")
        for r in seg_rows:
            sc = r.get("scenario", {}) or {}
            summ = (r.get("summary", {}) or {}).get("aggregate", {}) or {}
            p50 = float(summ.get("p50_return_pct", 0.0) or 0.0) * 100.0
            p10 = float(summ.get("p10_return_pct", 0.0) or 0.0) * 100.0
            lines.append(
                f"| {sc.get('segment_parent')} | {sc.get('segment_window')} | {int(sc.get('end_offset_days', 0) or 0)} | {p50:.2f} | {p10:.2f} | {summ.get('symbols',0)} | {r.get('bundle_path','')} |"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _evaluate_acceptance(results: list[dict], segmented_90d: dict, cfg: dict) -> dict:
    acceptance_path = str(cfg.get("acceptance") or "")
    base_cfg = cfg.get("baseline") or {}
    stress_cfg = cfg.get("stress") or {}
    seg_cfg = cfg.get("segmented") or {}

    days = int(cfg.get("days", 90) or 90)
    prefixes = cfg.get("prefixes") or ["base_", "stress_"]
    if not isinstance(prefixes, list) or not prefixes:
        prefixes = ["base_", "stress_"]
    prefixes = [str(x) for x in prefixes if str(x)]

    base_p50_min = float(base_cfg.get("p50_min_pct", 0.0) or 0.0)
    base_p10_min = float(base_cfg.get("p10_min_pct", -2.0) or -2.0)
    base_req_seg = bool(base_cfg.get("require_segmented", True))

    stress_p50_min = float(stress_cfg.get("p50_min_pct", 0.0) or 0.0)
    stress_p10_min = float(stress_cfg.get("p10_min_pct", -2.0) or -2.0)
    stress_req_seg = bool(stress_cfg.get("require_segmented", True))

    seg_p50_min = float(seg_cfg.get("p50_min_pct", 0.0) or 0.0)

    seg_parents: dict[str, dict] = {}
    try:
        for p in (segmented_90d.get("parents") or []) if isinstance(segmented_90d, dict) else []:
            if not isinstance(p, dict):
                continue
            name = str(p.get("scenario") or "")
            if not name:
                continue
            seg_parents[name] = p
    except Exception:
        seg_parents = {}

    report: dict = {
        "acceptance": acceptance_path,
        "criteria": {
            "days": days,
            "prefixes": prefixes,
            "baseline": {"p50_min_pct": base_p50_min, "p10_min_pct": base_p10_min, "require_segmented": base_req_seg},
            "stress": {"p50_min_pct": stress_p50_min, "p10_min_pct": stress_p10_min, "require_segmented": stress_req_seg},
            "segmented": {"p50_min_pct": seg_p50_min},
        },
        "required_scenarios": [],
        "scenarios": {},
        "ok": True,
        "reasons": [],
    }

    def _pick_kind(name: str) -> str:
        if name.startswith("base_"):
            return "baseline"
        if name.startswith("stress_"):
            return "stress"
        return "other"

    for r in results:
        sc = r.get("scenario", {}) or {}
        name = str(sc.get("name") or "")
        if not name:
            continue
        if str(sc.get("segment_parent") or ""):
            continue
        if int(sc.get("days", 0) or 0) != int(days):
            continue
        if not any(name.startswith(p) for p in prefixes):
            continue
        report["required_scenarios"].append(name)

        kind = _pick_kind(name)
        summ = (r.get("summary", {}) or {}).get("aggregate", {}) or {}
        rc = int(r.get("returncode", 0) or 0)
        p50_pct = float(summ.get("p50_return_pct", 0.0) or 0.0) * 100.0
        p10_pct = float(summ.get("p10_return_pct", 0.0) or 0.0) * 100.0

        ok = True
        segmented_pass: str | bool = ""

        if rc != 0 or not summ:
            ok = False
            report["reasons"].append(f"{name}: backtest_failed_or_no_summary")
        if kind == "baseline":
            if p50_pct <= base_p50_min:
                ok = False
                report["reasons"].append(f"{name}: baseline_p50_le_{base_p50_min}")
            if p10_pct <= base_p10_min:
                ok = False
                report["reasons"].append(f"{name}: baseline_p10_le_{base_p10_min}")
            if base_req_seg:
                p = seg_parents.get(name)
                if not p:
                    ok = False
                    segmented_pass = "MISSING"
                    report["reasons"].append(f"{name}: segmented_missing")
                else:
                    seg_ok = True
                    for seg in (p.get("segments") or [])[: int(segmented_90d.get("count", 0) or 0)]:
                        try:
                            sp50_pct = float(seg.get("p50_return_pct", 0.0) or 0.0) * 100.0
                        except Exception:
                            sp50_pct = 0.0
                        if sp50_pct <= seg_p50_min:
                            seg_ok = False
                            break
                    segmented_pass = bool(seg_ok)
                    if not seg_ok:
                        ok = False
                        report["reasons"].append(f"{name}: segmented_p50_not_all_gt_{seg_p50_min}")
        elif kind == "stress":
            if p50_pct <= stress_p50_min:
                ok = False
                report["reasons"].append(f"{name}: stress_p50_le_{stress_p50_min}")
            if p10_pct <= stress_p10_min:
                ok = False
                report["reasons"].append(f"{name}: stress_p10_le_{stress_p10_min}")
            if stress_req_seg:
                p = seg_parents.get(name)
                if not p:
                    ok = False
                    segmented_pass = "MISSING"
                    report["reasons"].append(f"{name}: segmented_missing")
                else:
                    seg_ok = True
                    for seg in (p.get("segments") or [])[: int(segmented_90d.get("count", 0) or 0)]:
                        try:
                            sp50_pct = float(seg.get("p50_return_pct", 0.0) or 0.0) * 100.0
                        except Exception:
                            sp50_pct = 0.0
                        if sp50_pct <= seg_p50_min:
                            seg_ok = False
                            break
                    segmented_pass = bool(seg_ok)
                    if not seg_ok:
                        ok = False
                        report["reasons"].append(f"{name}: segmented_p50_not_all_gt_{seg_p50_min}")

        report["scenarios"][name] = {
            "kind": kind,
            "ok": bool(ok),
            "returncode": int(rc),
            "p50_pct": float(p50_pct),
            "p10_pct": float(p10_pct),
            "segmented_pass": segmented_pass,
        }
        if not ok:
            report["ok"] = False

    if not report["required_scenarios"]:
        report["ok"] = False
        report["reasons"].append("no_required_scenarios_found")
    report["required_scenarios"] = sorted(set(report["required_scenarios"]))
    report["reasons"] = sorted(set([str(x) for x in (report.get("reasons") or []) if str(x)]))
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols-csv", required=True)
    ap.add_argument("--max-symbols", type=int, default=10)
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--stop-bps-sim", type=float, default=350.0)
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--python-bin", default="")
    ap.add_argument("--min-hold-hours", type=int, default=4)
    ap.add_argument("--binance-offline", action="store_true")
    ap.add_argument("--days", default="90,365")
    ap.add_argument("--modes", default="short_only,long_short")
    ap.add_argument("--fast-slows", default="24/72,48/144")
    ap.add_argument("--no-stress", action="store_true")
    ap.add_argument("--max-scenarios", type=int, default=0)
    ap.add_argument("--segmented-90d", action="store_true")
    ap.add_argument("--segmented-90d-window-days", type=int, default=30)
    ap.add_argument("--segmented-90d-count", type=int, default=3)
    ap.add_argument("--signal-confirm", default="off", choices=["off", "on", "both"])
    ap.add_argument("--signal-confirm-bars", type=int, default=1)
    ap.add_argument("--chop-filter", default="off", choices=["off", "on", "both"])
    ap.add_argument("--chop-ratio-max", type=float, default=1.0)
    ap.add_argument("--chop-window-bars", type=int, default=48)
    ap.add_argument("--vol-filter", default="off", choices=["off", "on", "both"])
    ap.add_argument("--vol-min-bps", type=float, default=0.0)
    ap.add_argument("--vol-window-bars", type=int, default=48)
    ap.add_argument("--trend-z-filter", default="off", choices=["off", "on", "both"])
    ap.add_argument("--trend-z-min", type=float, default=0.0)
    ap.add_argument("--trend-z-window-bars", type=int, default=48)
    ap.add_argument("--ema-spread", default="off", choices=["off", "on", "both"])
    ap.add_argument("--ema-spread-min-bps", type=float, default=0.0)
    ap.add_argument("--trend-filter", default="off", choices=["off", "on", "both"])
    ap.add_argument("--trend-strength-min-bps", type=float, default=0.0)
    ap.add_argument("--trend-price-below-slow-min-bps", type=float, default=0.0)
    ap.add_argument("--acceptance", default="configs/profitability_backtest_acceptance.json")
    ap.add_argument("--no-acceptance", action="store_true")
    args = ap.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    python_bin = str(args.python_bin or "").strip() or os.environ.get("PYTHON_BIN", "").strip() or "python"
    output_dir = Path(str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports").resolve()
    symbols_csv = Path(str(args.symbols_csv)).resolve()

    syms = _read_symbols_csv(symbols_csv)
    syms_used = sorted(dict.fromkeys(syms))[: max(1, int(args.max_symbols))]
    filtered_csv = output_dir / "backtests" / "inputs" / f"symbols_whitelist_filtered_{_utc_ms()}.csv"
    _write_symbols_csv(filtered_csv, syms_used)

    days_list: list[int] = []
    for x in str(args.days or "").split(","):
        x = x.strip()
        if not x:
            continue
        try:
            days_list.append(int(x))
        except Exception:
            continue
    if not days_list:
        days_list = [90, 365]
    modes = [m.strip() for m in str(args.modes or "").split(",") if m.strip()]
    if not modes:
        modes = ["short_only", "long_short"]

    fast_slow_pairs: list[tuple[int, int]] = []
    for x in str(args.fast_slows or "").split(","):
        x = x.strip()
        if not x:
            continue
        if "/" not in x:
            continue
        a, b = x.split("/", 1)
        try:
            fast_slow_pairs.append((int(a), int(b)))
        except Exception:
            continue
    base_scenarios = _make_scenarios(
        days_list=days_list,
        modes=modes,
        include_stress=(not bool(args.no_stress)),
        fast_slow_pairs=fast_slow_pairs,
    )
    if int(args.max_scenarios or 0) > 0:
        n = int(args.max_scenarios)
        picked: list[tuple[int, str, int, int]] = []
        seen: set[tuple[int, str, int, int]] = set()
        for sc in base_scenarios:
            key = (int(sc.days), str(sc.mode), int(sc.fast), int(sc.slow))
            if key in seen:
                continue
            seen.add(key)
            picked.append(key)
            if len(picked) >= n:
                break
        picked_set = set(picked)
        base_scenarios = [sc for sc in base_scenarios if (int(sc.days), str(sc.mode), int(sc.fast), int(sc.slow)) in picked_set]
    scenarios: list[Scenario] = []
    segmented_90d = bool(args.segmented_90d)
    seg_win_days = max(1, int(args.segmented_90d_window_days or 30))
    seg_cnt = max(1, int(args.segmented_90d_count or 3))
    signal_confirm_mode = str(args.signal_confirm or "off").strip().lower()
    signal_confirm_bars = max(1, int(args.signal_confirm_bars or 1))
    chop_mode = str(args.chop_filter or "off").strip().lower()
    chop_ratio_max = float(args.chop_ratio_max or 1.0)
    chop_window_bars = max(2, int(args.chop_window_bars or 48))
    vol_mode = str(args.vol_filter or "off").strip().lower()
    vol_min_bps = float(args.vol_min_bps or 0.0)
    vol_window_bars = max(2, int(args.vol_window_bars or 48))
    trend_z_mode = str(args.trend_z_filter or "off").strip().lower()
    trend_z_min = float(args.trend_z_min or 0.0)
    trend_z_window_bars = max(2, int(args.trend_z_window_bars or 48))
    ema_spread_mode = str(args.ema_spread or "off").strip().lower()
    ema_spread_min_bps = float(args.ema_spread_min_bps or 0.0)
    trend_filter_mode = str(args.trend_filter or "off").strip().lower()
    tf_min_bps = float(args.trend_strength_min_bps or 0.0)
    tf_price_below_slow_min_bps = float(args.trend_price_below_slow_min_bps or 0.0)
    for sc0 in base_scenarios:
        variants: list[Scenario] = []
        sc_enabled = bool(signal_confirm_mode in {"on", "both"} and int(signal_confirm_bars) > 1)
        chop_enabled = bool(chop_mode in {"on", "both"} and float(chop_ratio_max) < 1.0)
        vol_enabled = bool(vol_mode in {"on", "both"} and float(vol_min_bps) > 0)
        tz_enabled = bool(trend_z_mode in {"on", "both"} and float(trend_z_min) > 0)
        sp_enabled = bool(ema_spread_mode in {"on", "both"} and float(ema_spread_min_bps) > 0)

        include_baseline = True
        if signal_confirm_mode == "on" and sc_enabled:
            include_baseline = False
        if chop_mode == "on" and chop_enabled:
            include_baseline = False
        if vol_mode == "on" and vol_enabled:
            include_baseline = False
        if trend_z_mode == "on" and tz_enabled:
            include_baseline = False
        if ema_spread_mode == "on" and sp_enabled:
            include_baseline = False
        if include_baseline:
            variants.append(sc0)

        if sc_enabled and signal_confirm_mode in {"on", "both"}:
            variants.append(
                Scenario(
                    name=f"{sc0.name}_sc{int(signal_confirm_bars)}",
                    days=int(sc0.days),
                    mode=str(sc0.mode),
                    fast=int(sc0.fast),
                    slow=int(sc0.slow),
                    fee_add_bps=float(sc0.fee_add_bps),
                    slip_add_bps=float(sc0.slip_add_bps),
                    signal_confirm_bars=int(signal_confirm_bars),
                )
            )
        if chop_enabled and chop_mode in {"on", "both"}:
            variants.append(
                Scenario(
                    name=f"{sc0.name}_ch{int(chop_window_bars)}_{int(chop_ratio_max * 100)}",
                    days=int(sc0.days),
                    mode=str(sc0.mode),
                    fast=int(sc0.fast),
                    slow=int(sc0.slow),
                    fee_add_bps=float(sc0.fee_add_bps),
                    slip_add_bps=float(sc0.slip_add_bps),
                    chop_window_bars=int(chop_window_bars),
                    chop_ratio_max=float(chop_ratio_max),
                )
            )
        if vol_enabled and vol_mode in {"on", "both"}:
            variants.append(
                Scenario(
                    name=f"{sc0.name}_v{int(vol_window_bars)}_{int(vol_min_bps)}",
                    days=int(sc0.days),
                    mode=str(sc0.mode),
                    fast=int(sc0.fast),
                    slow=int(sc0.slow),
                    fee_add_bps=float(sc0.fee_add_bps),
                    slip_add_bps=float(sc0.slip_add_bps),
                    vol_window_bars=int(vol_window_bars),
                    vol_min_bps=float(vol_min_bps),
                )
            )
        if tz_enabled and trend_z_mode in {"on", "both"}:
            variants.append(
                Scenario(
                    name=f"{sc0.name}_tz{int(trend_z_window_bars)}_{int(trend_z_min * 100)}",
                    days=int(sc0.days),
                    mode=str(sc0.mode),
                    fast=int(sc0.fast),
                    slow=int(sc0.slow),
                    fee_add_bps=float(sc0.fee_add_bps),
                    slip_add_bps=float(sc0.slip_add_bps),
                    trend_z_window_bars=int(trend_z_window_bars),
                    trend_z_min=float(trend_z_min),
                )
            )
        if sp_enabled and ema_spread_mode in {"on", "both"}:
            variants.append(
                Scenario(
                    name=f"{sc0.name}_sp{int(ema_spread_min_bps)}",
                    days=int(sc0.days),
                    mode=str(sc0.mode),
                    fast=int(sc0.fast),
                    slow=int(sc0.slow),
                    fee_add_bps=float(sc0.fee_add_bps),
                    slip_add_bps=float(sc0.slip_add_bps),
                    ema_spread_min_bps=float(ema_spread_min_bps),
                )
            )
        if sc_enabled and sp_enabled and (not chop_enabled) and (not vol_enabled) and (not tz_enabled):
            combined = Scenario(
                name=f"{sc0.name}_sc{int(signal_confirm_bars)}_sp{int(ema_spread_min_bps)}",
                days=int(sc0.days),
                mode=str(sc0.mode),
                fast=int(sc0.fast),
                slow=int(sc0.slow),
                fee_add_bps=float(sc0.fee_add_bps),
                slip_add_bps=float(sc0.slip_add_bps),
                signal_confirm_bars=int(signal_confirm_bars),
                ema_spread_min_bps=float(ema_spread_min_bps),
            )
            if signal_confirm_mode == "on" and ema_spread_mode == "on":
                variants = [combined]
            else:
                variants.append(combined)
        if sc_enabled and sp_enabled and tz_enabled and (not chop_enabled) and (not vol_enabled):
            combined_tz = Scenario(
                name=f"{sc0.name}_sc{int(signal_confirm_bars)}_sp{int(ema_spread_min_bps)}_tz{int(trend_z_window_bars)}_{int(trend_z_min * 100)}",
                days=int(sc0.days),
                mode=str(sc0.mode),
                fast=int(sc0.fast),
                slow=int(sc0.slow),
                fee_add_bps=float(sc0.fee_add_bps),
                slip_add_bps=float(sc0.slip_add_bps),
                signal_confirm_bars=int(signal_confirm_bars),
                ema_spread_min_bps=float(ema_spread_min_bps),
                trend_z_window_bars=int(trend_z_window_bars),
                trend_z_min=float(trend_z_min),
            )
            if signal_confirm_mode == "on" and ema_spread_mode == "on" and trend_z_mode == "on":
                variants = [combined_tz]
            else:
                variants.append(combined_tz)
        if sc_enabled and sp_enabled and vol_enabled and (not chop_enabled):
            combined3 = Scenario(
                name=f"{sc0.name}_sc{int(signal_confirm_bars)}_sp{int(ema_spread_min_bps)}_v{int(vol_window_bars)}_{int(vol_min_bps)}",
                days=int(sc0.days),
                mode=str(sc0.mode),
                fast=int(sc0.fast),
                slow=int(sc0.slow),
                fee_add_bps=float(sc0.fee_add_bps),
                slip_add_bps=float(sc0.slip_add_bps),
                signal_confirm_bars=int(signal_confirm_bars),
                ema_spread_min_bps=float(ema_spread_min_bps),
                vol_window_bars=int(vol_window_bars),
                vol_min_bps=float(vol_min_bps),
            )
            if signal_confirm_mode == "on" and ema_spread_mode == "on" and vol_mode == "on":
                variants = [combined3]
            else:
                variants.append(combined3)
        if sc_enabled and sp_enabled and chop_enabled and (not vol_enabled):
            combined3 = Scenario(
                name=f"{sc0.name}_sc{int(signal_confirm_bars)}_sp{int(ema_spread_min_bps)}_ch{int(chop_window_bars)}_{int(chop_ratio_max * 100)}",
                days=int(sc0.days),
                mode=str(sc0.mode),
                fast=int(sc0.fast),
                slow=int(sc0.slow),
                fee_add_bps=float(sc0.fee_add_bps),
                slip_add_bps=float(sc0.slip_add_bps),
                signal_confirm_bars=int(signal_confirm_bars),
                ema_spread_min_bps=float(ema_spread_min_bps),
                chop_window_bars=int(chop_window_bars),
                chop_ratio_max=float(chop_ratio_max),
            )
            if signal_confirm_mode == "on" and ema_spread_mode == "on" and chop_mode == "on":
                variants = [combined3]
            else:
                variants.append(combined3)
        if sc_enabled and sp_enabled and chop_enabled and vol_enabled:
            combined4 = Scenario(
                name=f"{sc0.name}_sc{int(signal_confirm_bars)}_sp{int(ema_spread_min_bps)}_v{int(vol_window_bars)}_{int(vol_min_bps)}_ch{int(chop_window_bars)}_{int(chop_ratio_max * 100)}",
                days=int(sc0.days),
                mode=str(sc0.mode),
                fast=int(sc0.fast),
                slow=int(sc0.slow),
                fee_add_bps=float(sc0.fee_add_bps),
                slip_add_bps=float(sc0.slip_add_bps),
                signal_confirm_bars=int(signal_confirm_bars),
                ema_spread_min_bps=float(ema_spread_min_bps),
                vol_window_bars=int(vol_window_bars),
                vol_min_bps=float(vol_min_bps),
                chop_window_bars=int(chop_window_bars),
                chop_ratio_max=float(chop_ratio_max),
            )
            if signal_confirm_mode == "on" and ema_spread_mode == "on" and vol_mode == "on" and chop_mode == "on":
                variants = [combined4]
            else:
                variants.append(combined4)
        if trend_filter_mode in {"on", "both"}:
            tf_tag = "tf"
            if tf_min_bps > 0:
                tf_tag += f"{int(tf_min_bps)}"
            if tf_price_below_slow_min_bps > 0:
                tf_tag += f"_pbs{int(tf_price_below_slow_min_bps)}"
            variants.append(
                Scenario(
                    name=f"{sc0.name}_{tf_tag}",
                    days=int(sc0.days),
                    mode=str(sc0.mode),
                    fast=int(sc0.fast),
                    slow=int(sc0.slow),
                    fee_add_bps=float(sc0.fee_add_bps),
                    slip_add_bps=float(sc0.slip_add_bps),
                    trend_filter_enabled=True,
                    trend_strength_min_bps=float(tf_min_bps),
                    trend_price_below_slow_min_bps=float(tf_price_below_slow_min_bps),
                )
            )
        for sc in variants:
            scenarios.append(sc)
            if segmented_90d and int(sc.days) == 90:
                for i in range(seg_cnt):
                    end_off = int(i * seg_win_days)
                    left = int(end_off + seg_win_days)
                    right = int(end_off)
                    scenarios.append(
                        Scenario(
                            name=f"{sc.name}_seg{i+1}_{seg_win_days}d_endoff{end_off}d",
                            days=int(seg_win_days),
                            mode=str(sc.mode),
                            fast=int(sc.fast),
                            slow=int(sc.slow),
                            fee_add_bps=float(sc.fee_add_bps),
                            slip_add_bps=float(sc.slip_add_bps),
                            end_offset_days=int(end_off),
                            segment_parent=str(sc.name),
                            segment_window=f"[{left}d_ago,{right}d_ago]",
                            signal_confirm_bars=int(sc.signal_confirm_bars or 1),
                            chop_window_bars=int(sc.chop_window_bars or 48),
                            chop_ratio_max=float(sc.chop_ratio_max or 1.0),
                            vol_window_bars=int(sc.vol_window_bars or 48),
                            vol_min_bps=float(sc.vol_min_bps or 0.0),
                            trend_z_window_bars=int(sc.trend_z_window_bars or 48),
                            trend_z_min=float(sc.trend_z_min or 0.0),
                            ema_spread_min_bps=float(sc.ema_spread_min_bps or 0.0),
                            trend_filter_enabled=bool(sc.trend_filter_enabled),
                            trend_strength_min_bps=float(sc.trend_strength_min_bps or 0.0),
                            trend_price_below_slow_min_bps=float(sc.trend_price_below_slow_min_bps or 0.0),
                        )
                    )
    results: list[dict] = []

    report_dir = output_dir / "backtests"
    report_dir.mkdir(parents=True, exist_ok=True)
    report_prefix = report_dir / f"profitability_feasibility_report_{_utc_ms()}"
    for sc in scenarios:
        rc, bundle_path = _run_backtest(
            python_bin=python_bin,
            repo_root=repo_root,
            output_dir=output_dir,
            symbols_csv=filtered_csv,
            scenario=sc,
            stop_bps_sim=float(args.stop_bps_sim),
            interval=str(args.interval),
            min_hold_hours=int(args.min_hold_hours),
            binance_offline=bool(args.binance_offline),
        )
        row = {"scenario": sc.__dict__, "returncode": rc, "bundle_path": str(bundle_path).replace("\\", "/") if bundle_path else None}
        if rc == 0 and bundle_path and bundle_path.exists():
            bundle = _load_json(bundle_path)
            row["summary"] = _summarize_bundle(bundle)
        results.append(row)
        _write_json(report_prefix.with_suffix(".progress.json"), {"results": results})

    cfg = {
        "generated_at_utc_ms": _utc_ms(),
        "symbols_csv": str(symbols_csv).replace("\\", "/"),
        "symbols_used": syms_used,
        "stop_bps_sim": float(args.stop_bps_sim),
        "interval": str(args.interval),
        "min_hold_hours": int(args.min_hold_hours),
        "binance_offline": bool(args.binance_offline),
        "days": days_list,
        "modes": modes,
        "include_stress": (not bool(args.no_stress)),
        "segmented_90d_enabled": bool(segmented_90d),
        "segmented_90d_window_days": int(seg_win_days),
        "segmented_90d_count": int(seg_cnt),
        "trend_filter": str(trend_filter_mode),
    }
    segmented_report: dict = {"enabled": bool(segmented_90d), "window_days": int(seg_win_days), "count": int(seg_cnt), "parents": []}
    if segmented_90d:
        parents: dict[str, list[dict]] = {}
        for r in results:
            sc = r.get("scenario", {}) or {}
            parent = str(sc.get("segment_parent") or "")
            if not parent:
                continue
            summ = (r.get("summary", {}) or {}).get("aggregate", {}) or {}
            parents.setdefault(parent, []).append(
                {
                    "segment_window": str(sc.get("segment_window") or ""),
                    "end_offset_days": int(sc.get("end_offset_days", 0) or 0),
                    "returncode": int(r.get("returncode", 0) or 0),
                    "p50_return_pct": float(summ.get("p50_return_pct", 0.0) or 0.0),
                    "p10_return_pct": float(summ.get("p10_return_pct", 0.0) or 0.0),
                    "symbols": int(summ.get("symbols", 0) or 0),
                    "bundle_path": str(r.get("bundle_path") or ""),
                }
            )
        for parent, segs in parents.items():
            segs_sorted = sorted(segs, key=lambda x: int(x.get("end_offset_days", 0) or 0))
            segs_sorted = segs_sorted[: int(seg_cnt)]
            ok = (len(segs_sorted) == int(seg_cnt)) and all(int(s.get("returncode", 1) or 1) == 0 and float(s.get("p50_return_pct", 0.0) or 0.0) > 0.0 for s in segs_sorted)
            segmented_report["parents"].append({"scenario": parent, "pass": bool(ok), "segments": segs_sorted})
        segmented_report["parents"].sort(key=lambda x: str(x.get("scenario") or ""))
    acceptance_cfg = {}
    acceptance_eval: dict = {}
    if not bool(args.no_acceptance):
        acc_path = Path(str(args.acceptance or "").strip() or "configs/profitability_backtest_acceptance.json").resolve()
        acceptance_cfg = _load_json_safe(acc_path)
        if acceptance_cfg:
            acceptance_eval = _evaluate_acceptance(results=results, segmented_90d=segmented_report, cfg={"acceptance": str(acc_path).replace("\\", "/"), **acceptance_cfg})
            cfg["acceptance_eval"] = acceptance_eval

    out_json = report_prefix.with_suffix(".json")
    out_md = report_prefix.with_suffix(".md")
    _write_json(out_json, {"config": cfg, "results": results, "segmented_90d": segmented_report, "acceptance_eval": acceptance_eval})
    out_md.write_text(_render_markdown(results, cfg), encoding="utf-8")
    print(json.dumps({"report_json": str(out_json).replace('\\', '/'), "report_md": str(out_md).replace('\\', '/')}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
