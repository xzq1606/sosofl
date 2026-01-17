import os
from datetime import datetime
from pathlib import Path

import pandas as pd


def main():
    output_dir = os.environ.get("OUTPUT_DIR", "reports")
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    trade_plan = os.environ.get("TRADE_PLAN")
    instructions = os.environ.get("DAILY_INSTRUCTIONS")
    total_capital_budget = float(os.environ.get("TOTAL_CAPITAL_BUDGET", "10000"))
    leverage = float(os.environ.get("LEVERAGE", "1.0"))

    df_plan = pd.read_csv(trade_plan) if (trade_plan and Path(trade_plan).exists()) else pd.DataFrame()
    df_ins = pd.read_csv(instructions) if (instructions and Path(instructions).exists()) else pd.DataFrame()
    if not df_ins.empty and "Symbol" in df_ins.columns and not df_plan.empty and "Symbol" in df_plan.columns:
        df = df_plan.merge(df_ins, on="Symbol", how="left")
    else:
        df = df_plan if not df_plan.empty else pd.DataFrame(columns=["Symbol"])

    if df.empty:
        df = pd.DataFrame(columns=["Symbol"])

    if "Weight" not in df.columns:
        df["Weight"] = 0.0

    df["Capital"] = (pd.to_numeric(df["Weight"], errors="coerce").fillna(0.0) * float(total_capital_budget)).astype(float)
    df["Leverage"] = float(leverage)
    df["Mode"] = os.environ.get("EXECUTOR_MODE", "dry_run")

    cols = [
        "Symbol",
        "Weight",
        "Capital",
        "Leverage",
        "MakerProbThreshold",
        "EntryOffsetBps",
        "FallbackOffsetBps",
        "AtrStopMult",
        "Mode",
    ]
    for c in cols:
        if c not in df.columns:
            df[c] = ""
    df = df[cols]

    date = datetime.utcnow().strftime("%Y%m%d")
    out = f"{output_dir}/execution_plan_{date}.csv"
    df.to_csv(out, index=False)
    print(f"Saved to {out}")
    return out


if __name__ == "__main__":
    main()

