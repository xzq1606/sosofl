from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(_read_text(path))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _read_policy_limits() -> dict:
    raw = str(os.environ.get("RISK_POLICY_PATH", "configs/risk_policy.json") or "configs/risk_policy.json").strip()
    p = Path(raw).resolve()
    obj = _read_json(p) if p.exists() else {}
    limits = obj.get("limits", {}) if isinstance(obj.get("limits", {}), dict) else {}
    return limits if isinstance(limits, dict) else {}


def _load_symbols_from_csv(path: Path) -> list[str]:
    import csv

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
        return out


def _publish_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".tmp")
    shutil.copyfile(src, tmp)
    os.replace(str(tmp), str(dst))


def _pick_date_utc() -> str:
    return datetime.utcnow().strftime("%Y%m%d")

def _latest_locked_cfg(out_root: Path) -> str | None:
    base = out_root / "plan_gen" / "locked_cfgs"
    if not base.exists():
        return None
    cands = sorted(base.glob("directional_short_perp_plan_gen_locked_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return cands[0].as_posix() if cands else None


def _run_generator(
    *,
    kind: str,
    stage_dir: Path,
    symbols: list[str],
    max_positions: int,
    cfg_path: str,
    total_capital_budget: float | None,
    leverage: float | None,
    executor_mode: str,
) -> dict:
    old = list(sys.argv)
    try:
        if kind == "baseline":
            from tools.generate_directional_short_plan import main as gen

            sys.argv = [
                "tools/generate_directional_short_plan.py",
                "--output-dir",
                str(stage_dir),
                "--symbols",
                ",".join(symbols),
                "--max-positions",
                str(int(max_positions)),
                "--total-capital-budget",
                str(float(total_capital_budget or 0.0)),
                "--leverage",
                str(float(leverage or 1.0)),
                "--executor-mode",
                str(executor_mode),
            ]
            gen()
            return {"ok": True, "kind": "baseline"}

        if kind == "alpha":
            from tools.generate_directional_short_perp_plan import main as gen

            argv = [
                "tools/generate_directional_short_perp_plan.py",
                "--output-dir",
                str(stage_dir),
                "--cfg",
                str(cfg_path),
                "--symbols",
                ",".join(symbols),
                "--max-positions",
                str(int(max_positions)),
            ]
            if total_capital_budget is not None and float(total_capital_budget) > 0:
                argv += ["--total-capital-budget", str(float(total_capital_budget))]
            if leverage is not None and float(leverage) > 0:
                argv += ["--leverage", str(float(leverage))]
            if str(executor_mode or "").strip():
                argv += ["--executor-mode", str(executor_mode)]
            sys.argv = argv
            gen()
            return {"ok": True, "kind": "alpha"}

        raise SystemExit(f"unknown generator kind: {kind}")
    finally:
        sys.argv = old


def _resolve_strategy(strategy: str, *, error_budget: dict) -> tuple[str, list[str]]:
    s = str(strategy or "").strip().lower()
    if not s:
        s = "auto"
    reasons: list[str] = []
    freeze = bool(error_budget.get("freeze_change", False))
    if s == "baseline":
        if freeze:
            reasons.append("freeze_change=true keep_baseline")
        return "baseline", reasons
    if s == "alpha":
        if freeze:
            reasons.append("freeze_change=true force_fallback_to_baseline")
            return "baseline", reasons
        return "alpha", reasons
    if s == "auto":
        if freeze:
            reasons.append("freeze_change=true auto_fallback_to_baseline")
            return "baseline", reasons
        return "alpha", reasons
    raise SystemExit(f"invalid --strategy: {strategy}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--strategy", default="auto")
    ap.add_argument("--alpha-cfg", default="configs/directional_short_perp_plan_gen.json")
    ap.add_argument("--alpha-cfg-latest-locked", action="store_true")
    ap.add_argument("--whitelist-csv", default="configs/whitelists/universe_active.csv")
    ap.add_argument("--symbols", default="")
    ap.add_argument("--max-positions", type=int, default=10)
    ap.add_argument("--total-capital-budget", type=float, default=-1.0)
    ap.add_argument("--leverage", type=float, default=-1.0)
    ap.add_argument("--executor-mode", default="")
    ap.add_argument("--publish", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "/var/lib/quant-sosofl/phase_e_current"
    out_root = Path(out_dir).resolve()

    if bool(args.publish):
        try:
            from tools.phase_e_control_plane import acquire_control_plane_lock, control_plane_enforced, control_plane_unlocked
        except Exception:
            acquire_control_plane_lock = None
            control_plane_enforced = lambda: False
            control_plane_unlocked = lambda: True
        if bool(control_plane_enforced()):
            if not bool(control_plane_unlocked()):
                raise SystemExit(
                    "PHASEE_CONTROL_PLANE locked (set PHASEE_CONTROL_PLANE_UNLOCK=1 and matching TOKEN/TOKEN_CONFIRM)"
                )
            if callable(acquire_control_plane_lock):
                ok, reason = acquire_control_plane_lock()
                if not ok:
                    raise SystemExit(f"PHASEE_CONTROL_PLANE busy: {reason}")

    error_budget_path = out_root / "error_budget_report.json"
    error_budget = _read_json(error_budget_path) if error_budget_path.exists() else {}

    resolved_strategy, strategy_reasons = _resolve_strategy(str(args.strategy), error_budget=error_budget)

    alpha_cfg_path = str(args.alpha_cfg)
    if bool(args.alpha_cfg_latest_locked):
        locked = _latest_locked_cfg(out_root)
        if locked:
            alpha_cfg_path = locked
    strict_ab = str(os.environ.get("SHORT_ONLY_STRICT_AB", "1") or "1").strip().upper() in {"1", "TRUE", "YES", "Y"}
    locked_cfg_used = None
    if resolved_strategy == "alpha" and strict_ab:
        locked = _latest_locked_cfg(out_root)
        if locked:
            locked_cfg_used = locked
            alpha_cfg_path = locked
        else:
            strategy_reasons.append("strict_ab_missing_locked_cfg_fallback_to_baseline")
            resolved_strategy = "baseline"

    wl_path = Path(str(args.whitelist_csv)).resolve()
    symbols = []
    if str(args.symbols or "").strip():
        symbols = [s.strip() for s in str(args.symbols).split(",") if s.strip()]
    elif wl_path.exists():
        symbols = [s.strip() for s in _load_symbols_from_csv(wl_path) if str(s).strip()]
    if not symbols:
        raise SystemExit("No symbols")

    limits = _read_policy_limits()
    policy_max_pos = 0
    try:
        policy_max_pos = int(limits.get("max_positions_count", 0) or 0)
    except Exception:
        policy_max_pos = 0

    max_positions = int(args.max_positions)
    if policy_max_pos > 0:
        max_positions = min(int(max_positions), int(policy_max_pos))
    if max_positions > 0:
        symbols = symbols[:max_positions]

    cap_env = str(os.environ.get("MAX_TOTAL_NOTIONAL", "") or "").strip()
    cap = None
    if float(args.total_capital_budget) > 0:
        cap = float(args.total_capital_budget)
    elif cap_env:
        try:
            cap = float(cap_env)
        except Exception:
            cap = None
    if cap is None:
        try:
            policy_cap = float(limits.get("max_total_notional", 0.0) or 0.0)
        except Exception:
            policy_cap = 0.0
        if policy_cap > 0:
            cap = float(policy_cap)
    lev = float(args.leverage) if float(args.leverage) > 0 else None
    exec_mode = str(args.executor_mode or "").strip() or str(os.environ.get("EXECUTOR_MODE", "") or "").strip() or "dry_run"

    date = _pick_date_utc()
    stage_dir = out_root / "plan_gen" / "stage" / f"{date}_{int(time.time())}_{resolved_strategy}"
    stage_dir.mkdir(parents=True, exist_ok=True)

    gen_res = _run_generator(
        kind=resolved_strategy,
        stage_dir=stage_dir,
        symbols=symbols,
        max_positions=max_positions,
        cfg_path=str(alpha_cfg_path),
        total_capital_budget=cap,
        leverage=lev,
        executor_mode=exec_mode,
    )

    stage_plan = stage_dir / f"execution_plan_{date}.csv"
    if not stage_plan.exists():
        cands = sorted(stage_dir.glob("execution_plan_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
        stage_plan = cands[0] if cands else stage_plan
    if not stage_plan.exists():
        raise SystemExit("missing_execution_plan_in_stage")

    report = {
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "date": date,
        "strategy": str(resolved_strategy),
        "strategy_reasons": strategy_reasons,
        "strict_ab": bool(strict_ab),
        "locked_cfg_used": locked_cfg_used,
        "error_budget_present": bool(error_budget),
        "error_budget": {"freeze_change": error_budget.get("freeze_change"), "freeze_reasons": error_budget.get("freeze_reasons"), "ts_ms": error_budget.get("ts_ms")},
        "max_positions": int(max_positions),
        "symbols_count": int(len(symbols)),
        "symbols": symbols,
        "capital_budget": cap,
        "leverage": lev,
        "executor_mode": exec_mode,
        "alpha_cfg": str(alpha_cfg_path) if resolved_strategy == "alpha" else None,
        "stage_dir": stage_dir.as_posix(),
        "stage_execution_plan": stage_plan.as_posix(),
        "generator": gen_res,
    }

    if bool(args.publish):
        pub_dir = out_root / "plan_gen" / "published" / str(resolved_strategy)
        pub_dir.mkdir(parents=True, exist_ok=True)
        archived = pub_dir / f"execution_plan_{date}.csv"
        _publish_file(stage_plan, archived)
        target = out_root / f"execution_plan_{date}.csv"
        _publish_file(archived, target)
        (out_root / "execution_plan_latest.txt").write_text(str(date), encoding="utf-8")
        report["published"] = {
            "archived_execution_plan": archived.as_posix(),
            "active_execution_plan": target.as_posix(),
            "execution_plan_latest_txt": (out_root / "execution_plan_latest.txt").as_posix(),
        }
    else:
        report["published"] = {"enabled": False}

    _write_json(out_root / "plan_publish_report.json", report)
    try:
        p = out_root / "plan_publish_events.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(report, ensure_ascii=False) + "\n")
    except Exception:
        pass

    print(json.dumps({"ok": True, "strategy": resolved_strategy, "published": bool(args.publish)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
