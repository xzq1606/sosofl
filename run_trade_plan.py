import os
from datetime import datetime
from pathlib import Path

import pandas as pd


def main():
    output_dir = os.environ.get("OUTPUT_DIR", "reports")
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    whitelist = os.environ.get("WHITELIST")
    days = int(os.environ.get("DAYS", "7"))
    base_capital = float(os.environ.get("BASE_CAPITAL", "10000"))
    max_positions = int(os.environ.get("MAX_POSITIONS", "8"))
    deny = {s.strip() for s in str(os.environ.get("DENY_SYMBOLS", "") or "").split(",") if s.strip()}

    if whitelist and Path(whitelist).exists():
        df = pd.read_csv(whitelist)
        if "Symbol" in df.columns:
            symbols = [str(x) for x in df["Symbol"].dropna().tolist()]
        else:
            symbols = [str(x) for x in df.iloc[:, 0].dropna().tolist()]
    else:
        symbols = []

    symbols = [s for s in symbols if s]
    if deny:
        symbols = [s for s in symbols if s not in deny]
    if max_positions > 0:
        symbols = symbols[:max_positions]

    if symbols:
        w = 1.0 / float(len(symbols))
        rows = [{"Symbol": s, "Weight": w, "BaseCapital": base_capital} for s in symbols]
    else:
        rows = []

    dfp = pd.DataFrame(rows, columns=["Symbol", "Weight", "BaseCapital"])
    date = datetime.utcnow().strftime("%Y%m%d")
    out = f"{output_dir}/trade_plan_dynamic_{days}d_{date}.csv"
    dfp.to_csv(out, index=False)
    print(f"Saved to {out}")
    return out


if __name__ == "__main__":
    main()
