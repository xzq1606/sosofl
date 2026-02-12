from __future__ import annotations

import argparse
import csv
import json
import os
import time
from pathlib import Path

from src.core.data_feed import BinanceDataFeed


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(_read_text(path))
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _to_int(x: object, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return int(default)


def _to_float(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


def _load_symbols_csv(path: Path) -> list[str]:
    if not path.exists():
        return []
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
        out: list[str] = []
        for r in rd:
            s = str((r or {}).get(sym_col, "") or "").strip()
            if s:
                out.append(s)
        return sorted(set(out))


def _symbols_from_screening(out_root: Path) -> list[str]:
    rep = _read_json(out_root / "strategy_screening_report.json")
    xs = rep.get("universe", []) if isinstance(rep.get("universe", []), list) else []
    return sorted({str(x).strip() for x in xs if str(x).strip()})


def _returns_from_prices(px: list[float]) -> list[float]:
    out: list[float] = []
    for i in range(1, len(px)):
        p0 = float(px[i - 1])
        p1 = float(px[i])
        if p0 <= 0 or p1 <= 0:
            out.append(0.0)
        else:
            out.append((p1 - p0) / p0)
    return out


def _std(xs: list[float]) -> float | None:
    ys = [float(x) for x in xs if x is not None and float(x) == float(x)]
    if len(ys) < 10:
        return None
    mu = sum(ys) / float(len(ys))
    var = sum((x - mu) ** 2 for x in ys) / float(max(1, len(ys) - 1))
    return float(var**0.5)


def _render_md(rep: dict) -> str:
    lines = [
        "# Squeeze Risk Summary",
        "",
        f"- ts_ms: {rep.get('ts_ms')}",
        f"- status: {rep.get('status')}",
        "",
        "## Why",
        *([f"- {x}" for x in (rep.get("reasons") or [])] or ["- (none)"]),
        "",
        "## Suggested Actions",
        *([f"- {a.get('action')}: {a.get('reason')}" for a in (rep.get("suggested_actions") or []) if isinstance(a, dict)] or ["- (none)"]),
        "",
    ]
    return "\n".join(lines)


def build_report(output_dir: str, cfg_path: str) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    mode = str(cfg.get("mode", "observe") or "observe").strip().lower() or "observe"
    inputs_cfg = cfg.get("inputs", {}) if isinstance(cfg.get("inputs", {}), dict) else {}
    constraints = cfg.get("constraints", {}) if isinstance(cfg.get("constraints", {}), dict) else {}
    actions_cfg = cfg.get("actions", {}) if isinstance(cfg.get("actions", {}), dict) else {}

    now_ms = _now_ms()
    days = _to_int(inputs_cfg.get("lookback_days", 14), 14)
    interval = str(inputs_cfg.get("interval", "1h") or "1h")
    max_symbols = _to_int(inputs_cfg.get("max_symbols", 30), 30)

    wl = str(inputs_cfg.get("whitelist_csv", "universe_governance_whitelist.csv") or "universe_governance_whitelist.csv").strip()
    wl_path = (out_root / wl).resolve() if not Path(wl).is_absolute() else Path(wl).resolve()
    symbols = _load_symbols_csv(wl_path)
    if not symbols:
        symbols = _symbols_from_screening(out_root)
    symbols = symbols[: max(0, int(max_symbols))]

    cap_bar_up = float(_to_float(constraints.get("single_bar_up_cap", 0.06), 0.06) or 0.06)
    cap_vol = _to_float(constraints.get("return_std_cap", 0.05), 0.05)
    fail_risky = _to_int(constraints.get("fail_risky_symbols", 5), 5)

    feed = BinanceDataFeed()
    risky: list[dict] = []
    analyzed = 0
    max_up_all = None
    vol_all: list[float] = []
    for sym in symbols:
        data = feed.fetch_history_sdk(sym, days=int(days), interval=str(interval))
        if not data:
            continue
        px = [float(getattr(x, "perp_price", 0.0) or 0.0) for x in data if float(getattr(x, "perp_price", 0.0) or 0.0) > 0]
        if len(px) < 20:
            continue
        rets = _returns_from_prices(px)
        if not rets:
            continue
        max_up = max(float(x) for x in rets)
        sd = _std(rets)
        analyzed += 1
        if max_up_all is None or float(max_up) > float(max_up_all):
            max_up_all = float(max_up)
        if sd is not None:
            vol_all.append(float(sd))
        flag = (float(max_up) >= float(cap_bar_up)) or (sd is not None and cap_vol is not None and float(sd) >= float(cap_vol))
        if flag:
            risky.append({"symbol": sym, "max_up_return": float(max_up), "return_std": float(sd) if sd is not None else None})

    risky.sort(key=lambda x: float(x.get("max_up_return", 0.0) or 0.0), reverse=True)

    reasons: list[str] = []
    warnings: list[str] = []

    if analyzed <= 0:
        warnings.append("no_symbols_analyzed")
        status = "WARN"
    else:
        status = "PASS"
        if risky:
            warnings.append(f"risky_symbols={len(risky)}")
        if int(len(risky)) >= int(fail_risky):
            reasons.append(f"risky_symbols={len(risky)} cap<{int(fail_risky)}")
        if reasons:
            status = "FAIL"
        elif warnings:
            status = "WARN"

    if mode == "observe" and status == "FAIL":
        status = "WARN"
        warnings = [*warnings, *reasons]
        reasons = ["observe_mode_downgraded_fail_to_warn"]

    suggested_actions: list[dict] = []
    if mode != "observe":
        warn_action = str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
        fail_action = str(actions_cfg.get("fail_action", "REDUCE_POSITION_SIZE") or "REDUCE_POSITION_SIZE").strip().upper()
        if status == "FAIL":
            suggested_actions.append({"action": fail_action, "reason": "squeeze_risk_fail"})
        if status == "WARN":
            suggested_actions.append({"action": warn_action, "reason": "squeeze_risk_warn"})

    return {
        "schema": "squeeze_risk_report_v1",
        "ts_ms": int(now_ms),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "mode": mode,
        "status": status,
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "inputs": {
            "whitelist_csv": (wl_path.as_posix() if wl_path else None),
            "lookback_days": int(days),
            "interval": interval,
            "max_symbols": int(max_symbols),
        },
        "metrics": {
            "symbols_requested": int(len(symbols)),
            "symbols_analyzed": int(analyzed),
            "risky_symbols": int(len(risky)),
            "max_up_return_all": float(max_up_all) if max_up_all is not None else None,
            "return_std_p90": (sorted(vol_all)[int(0.9 * (len(vol_all) - 1))] if len(vol_all) >= 2 else (vol_all[0] if vol_all else None)),
        },
        "thresholds": {"single_bar_up_cap": float(cap_bar_up), "return_std_cap": float(cap_vol) if cap_vol is not None else None, "fail_risky_symbols": int(fail_risky)},
        "risky_top": risky[:12],
        "ok": status in {"PASS", "WARN"},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/squeeze_risk_policy.json")
    ap.add_argument("--write-report", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    out_root = Path(out_dir).resolve()
    if bool(args.write_report):
        _write_json(out_root / "squeeze_risk_report.json", rep)
    if bool(args.write_md):
        (out_root / "squeeze_risk_summary.md").write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps({"ok": bool(rep.get("ok", False)), "status": rep.get("status"), "reasons": (rep.get("reasons") or [])[:8]}, ensure_ascii=False))
    if str(rep.get("mode", "")).strip().lower() == "enforce" and str(rep.get("status", "")).strip().upper() == "FAIL":
        raise SystemExit("squeeze_risk FAIL (enforce)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

