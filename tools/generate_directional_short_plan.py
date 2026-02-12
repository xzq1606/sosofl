from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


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
        return sorted(set(out))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--whitelist-csv", default="")
    ap.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    ap.add_argument("--max-positions", type=int, default=2)
    ap.add_argument("--total-capital-budget", type=float, default=10000.0)
    ap.add_argument("--leverage", type=float, default=1.0)
    ap.add_argument("--executor-mode", default="dry_run")
    ap.add_argument("--maker-prob-threshold", type=float, default=0.6)
    ap.add_argument("--entry-offset-bps", type=float, default=1.0)
    ap.add_argument("--fallback-offset-bps", type=float, default=2.0)
    ap.add_argument("--atr-stop-mult", type=float, default=3.0)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    wl = str(args.whitelist_csv or "").strip()
    if wl:
        symbols = _load_symbols_from_csv(Path(wl).resolve())
    else:
        symbols = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    symbols = [s for s in symbols if s]
    if int(args.max_positions) > 0:
        symbols = symbols[: int(args.max_positions)]
    if not symbols:
        raise SystemExit("No symbols")

    w = 1.0 / float(len(symbols))
    date = datetime.utcnow().strftime("%Y%m%d")

    trade_plan_path = Path(output_dir) / f"trade_plan_directional_short_{date}.csv"
    daily_instructions_path = Path(output_dir) / f"daily_instructions_{date}.csv"

    import pandas as pd

    df_plan = pd.DataFrame([{"Symbol": s, "Weight": w, "BaseCapital": float(args.total_capital_budget)} for s in symbols])
    df_plan.to_csv(trade_plan_path, index=False)

    df_ins = pd.DataFrame(
        {
            "Symbol": symbols,
            "MakerProbThreshold": float(args.maker_prob_threshold),
            "EntryOffsetBps": float(args.entry_offset_bps),
            "FallbackOffsetBps": float(args.fallback_offset_bps),
            "AtrStopMult": float(args.atr_stop_mult),
        }
    )
    df_ins.to_csv(daily_instructions_path, index=False)

    os.environ["OUTPUT_DIR"] = str(output_dir)
    os.environ["TRADE_PLAN"] = str(trade_plan_path)
    os.environ["DAILY_INSTRUCTIONS"] = str(daily_instructions_path)
    os.environ["TOTAL_CAPITAL_BUDGET"] = str(float(args.total_capital_budget))
    os.environ["LEVERAGE"] = str(float(args.leverage))
    os.environ["EXECUTOR_MODE"] = str(args.executor_mode)

    from run_execution_plan import main as run_execution_plan

    plan_path = run_execution_plan()
    print(plan_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

