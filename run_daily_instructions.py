import os
from datetime import datetime
from pathlib import Path

import pandas as pd


def main():
    output_dir = os.environ.get("OUTPUT_DIR", "reports")
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    trade_plan = os.environ.get("TRADE_PLAN")
    maker_prob_threshold = float(os.environ.get("MAKER_PROB_THRESHOLD", "0.6"))
    entry_offset_bps = float(os.environ.get("ENTRY_OFFSET_BPS", "1.0"))
    fallback_offset_bps = float(os.environ.get("FALLBACK_OFFSET_BPS", "2.0"))
    atr_stop_mult = float(os.environ.get("ATR_STOP_MULT", "3.0"))

    df = pd.DataFrame(columns=["Symbol", "Weight", "BaseCapital"])
    if trade_plan and Path(trade_plan).exists():
        try:
            df = pd.read_csv(trade_plan)
        except Exception:
            df = pd.DataFrame(columns=["Symbol", "Weight", "BaseCapital"])

    if "Symbol" not in df.columns:
        df["Symbol"] = []

    out_df = pd.DataFrame(
        {
            "Symbol": df["Symbol"],
            "MakerProbThreshold": maker_prob_threshold,
            "EntryOffsetBps": entry_offset_bps,
            "FallbackOffsetBps": fallback_offset_bps,
            "AtrStopMult": atr_stop_mult,
        }
    )
    date = datetime.utcnow().strftime("%Y%m%d")
    out = f"{output_dir}/daily_instructions_{date}.csv"
    out_df.to_csv(out, index=False)
    print(f"Saved to {out}")
    return out


if __name__ == "__main__":
    main()
