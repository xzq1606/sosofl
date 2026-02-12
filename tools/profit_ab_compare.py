import argparse
import os
from copy import deepcopy
from pathlib import Path

import pandas as pd

def _run_case(case_env: dict, label: str, output_dir: str) -> pd.DataFrame:
    env_backup = dict(os.environ)
    try:
        for k, v in case_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = str(v)
        os.environ["OUTPUT_DIR"] = output_dir
        import run_universe_rank

        out_rank, _ = run_universe_rank.main()
        df = pd.read_csv(out_rank)
        df["Case"] = label
        return df
    finally:
        os.environ.clear()
        os.environ.update(env_backup)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--topn", type=int, default=20)
    ap.add_argument("--mode", default="dynamic", choices=["dynamic", "static"])
    ap.add_argument("--output", default="")
    ap.add_argument("--basis-bps", type=float, default=0.0)
    ap.add_argument("--cost-fee-bps", type=float, default=1.0)
    ap.add_argument("--cost-slippage-bps", type=float, default=3.0)
    args = ap.parse_args()

    base_env = {
        "TOPN": args.topn,
        "DAYS": args.days,
        "EXECUTION_MODE": args.mode,
        "BASIS_BPS": 0.0,
        "DISABLE_FUNDING": "1",
        "COST_STRESS_FEE_BPS": 0.0,
        "COST_STRESS_SLIPPAGE_BPS": 0.0,
        "MIN_COST_ADJ_RETURN": None,
    }
    improved_env = deepcopy(base_env)
    improved_env["DISABLE_FUNDING"] = "0"
    improved_env["BASIS_BPS"] = float(args.basis_bps)
    improved_env["COST_STRESS_FEE_BPS"] = float(args.cost_fee_bps)
    improved_env["COST_STRESS_SLIPPAGE_BPS"] = float(args.cost_slippage_bps)

    try:
        from tools.runtime_env import get_output_dir

        out_root = Path(get_output_dir())
    except Exception:
        out_root = Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")
    out_dir = (out_root / "ab").as_posix()
    Path(out_dir).mkdir(parents=True, exist_ok=True)

    df_a = _run_case(base_env, "BASELINE", out_dir)
    df_b = _run_case(improved_env, "IMPROVED", out_dir)

    key_cols = ["Symbol", "Net PnL (Total)", "ReturnPct", "Max Drawdown", "PnL_to_DD", "CostAdjNetPnL", "CostAdjReturnPct"]
    a = df_a[key_cols].set_index("Symbol").add_prefix("A_")
    b = df_b[key_cols].set_index("Symbol").add_prefix("B_")
    merged = a.join(b, how="outer")
    merged["Delta_CostAdjReturnPct"] = merged["B_CostAdjReturnPct"] - merged["A_CostAdjReturnPct"]
    merged["Delta_CostAdjNetPnL"] = merged["B_CostAdjNetPnL"] - merged["A_CostAdjNetPnL"]
    merged = merged.reset_index()

    out_path = str(args.output or (out_root / "profit_ab_compare.csv")).replace("\\", "/")
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    merged.to_csv(out_path, index=False)
    print(f"WROTE {out_path}")


if __name__ == "__main__":
    main()
