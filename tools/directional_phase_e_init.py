from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _utc_ts() -> str:
    return datetime.utcnow().strftime("%Y%m%d_%H%M%S")


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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
        out: list[str] = []
        for r in rd:
            s = str((r or {}).get(sym_col, "") or "").strip()
            if s:
                out.append(s)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-root", default="reports")
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--tag", default="directional_50")
    ap.add_argument("--profile", default="directional_short_scale50_phase_e")
    ap.add_argument("--plan-gen", default="directional_short")
    ap.add_argument("--plan-gen-cfg", default="configs/trendshort_expiry_overlay_plan_gen.json")
    ap.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    ap.add_argument("--symbols-csv", default="")
    ap.add_argument("--max-positions", type=int, default=2)
    ap.add_argument("--total-capital-budget", type=float, default=10000.0)
    ap.add_argument("--leverage", type=float, default=1.0)
    ap.add_argument("--executor-mode", default="dry_run")
    ap.add_argument("--trend-ma-fast", type=int, default=168)
    ap.add_argument("--trend-ma-mid", type=int, default=600)
    ap.add_argument("--trend-ma-slow", type=int, default=2376)
    ap.add_argument("--trend-confirm-bars", type=int, default=1)
    args = ap.parse_args()

    run_dir_raw = str(args.run_dir or "").strip()
    if run_dir_raw:
        run_dir = Path(run_dir_raw).resolve()
    else:
        out_root = Path(str(args.output_root)).resolve()
        run_dir = out_root / "runs" / f"{str(args.tag)}_{_utc_ts()}"
    (run_dir / "daily_beta_scans").mkdir(parents=True, exist_ok=True)
    (run_dir / "daily_reports").mkdir(parents=True, exist_ok=True)

    symbols_csv = str(args.symbols_csv or "").strip()
    if symbols_csv:
        syms = _read_symbols_csv(Path(symbols_csv).resolve())
        symbols = [s.strip() for s in syms if str(s).strip()]
    else:
        symbols = [s.strip() for s in str(args.symbols).split(",") if s.strip()]

    cfg = {
        "run_dir": run_dir.as_posix(),
        "created_ts_ms": int(time.time() * 1000),
        "profile": str(args.profile),
        "plan_gen": str(args.plan_gen),
        "plan_gen_cfg": str(args.plan_gen_cfg),
        "symbols": symbols,
        "max_positions": int(args.max_positions),
        "total_capital_budget": float(args.total_capital_budget),
        "leverage": float(args.leverage),
        "executor_mode": str(args.executor_mode),
        "trend": {
            "trend_ma_fast": int(args.trend_ma_fast),
            "trend_ma_mid": int(args.trend_ma_mid),
            "trend_ma_slow": int(args.trend_ma_slow),
            "trend_confirm_bars": int(args.trend_confirm_bars),
        },
    }
    _write_json(run_dir / "phase_e_config.json", cfg)

    plan_gen = str(args.plan_gen or "").strip()
    if not plan_gen:
        plan_gen = "directional_short"
    plan_gen = plan_gen.lower().strip()
    if plan_gen not in {"directional_short", "trendshort_expiry_overlay"}:
        raise SystemExit(f"Unsupported --plan-gen: {plan_gen}")

    if plan_gen == "directional_short":
        from tools.generate_directional_short_plan import main as _gen

        sys_argv = [
            "tools/generate_directional_short_plan.py",
            "--output-dir",
            str(run_dir),
            "--symbols",
            ",".join(symbols),
            "--max-positions",
            str(int(args.max_positions)),
            "--total-capital-budget",
            str(float(args.total_capital_budget)),
            "--leverage",
            str(float(args.leverage)),
            "--executor-mode",
            str(args.executor_mode),
        ]
    else:
        from tools.generate_trendshort_expiry_overlay_plan import main as _gen

        sys_argv = [
            "tools/generate_trendshort_expiry_overlay_plan.py",
            "--output-dir",
            str(run_dir),
            "--cfg",
            str(args.plan_gen_cfg),
            "--symbols",
            ",".join(symbols),
            "--max-positions",
            str(int(args.max_positions)),
            "--total-capital-budget",
            str(float(args.total_capital_budget)),
            "--leverage",
            str(float(args.leverage)),
            "--executor-mode",
            str(args.executor_mode),
        ]
    old = list(sys.argv)
    try:
        sys.argv = sys_argv
        _gen()
    finally:
        sys.argv = old

    (run_dir / "execution_plan_latest.txt").write_text(datetime.utcnow().strftime("%Y%m%d"), encoding="utf-8")
    print(json.dumps({"ok": True, "run_dir": run_dir.as_posix(), "profile": str(args.profile)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
