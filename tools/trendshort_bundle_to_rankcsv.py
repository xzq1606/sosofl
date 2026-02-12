import argparse
import csv
import json
from pathlib import Path


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default


def _to_int(x, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return default


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8", errors="ignore") or "{}")


def _write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fieldnames)
        wr.writeheader()
        for r in rows:
            wr.writerow({k: r.get(k, "") for k in fieldnames})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True, help="trendshort_backtest bundle_*.json")
    ap.add_argument("--out-csv", required=True, help="CSV compatible with universe_filter_from_csv")
    args = ap.parse_args(argv)

    b = Path(args.bundle).resolve()
    obj = _read_json(b)
    sums = obj.get("summaries", []) if isinstance(obj.get("summaries", []), list) else []

    rows = []
    for s in sums:
        if not isinstance(s, dict):
            continue
        rows.append(
            {
                "Symbol": str(s.get("symbol", "") or ""),
                "Days": _to_int(s.get("days", 0), 0),
                "Execution Mode": str(s.get("execution_mode", "") or ""),
                "QuoteVolume24h": "",
                "Net PnL (Total)": _to_float(s.get("Net PnL (Total)", 0.0), 0.0),
                "ReturnPct": _to_float(s.get("Net ReturnPct", 0.0), 0.0),
                "Max Drawdown": _to_float(s.get("Max Drawdown", 0.0), 0.0),
                "PnL_to_DD": _to_float(s.get("PnL_to_DD", 0.0), 0.0),
                "Total Funding": _to_float(s.get("Total Funding", 0.0), 0.0),
                "Total Fees": _to_float(s.get("Total Fees", 0.0), 0.0),
                "Maker Ratio": _to_float(s.get("Maker Ratio", 0.0), 0.0),
                "Avg Slippage (bps)": _to_float(s.get("Avg Slippage (bps)", 0.0), 0.0),
                "Trade Count": _to_int(s.get("Trade Count", 0), 0),
            }
        )

    fieldnames = [
        "Symbol",
        "Days",
        "Execution Mode",
        "QuoteVolume24h",
        "Net PnL (Total)",
        "ReturnPct",
        "Max Drawdown",
        "PnL_to_DD",
        "Total Funding",
        "Total Fees",
        "Maker Ratio",
        "Avg Slippage (bps)",
        "Trade Count",
    ]
    rows_sorted = sorted(rows, key=lambda r: _to_float(r.get("Net PnL (Total)", 0.0), 0.0), reverse=True)
    _write_csv(Path(args.out_csv).resolve(), rows_sorted, fieldnames)
    print(
        json.dumps(
            {"bundle": b.as_posix(), "out_csv": str(Path(args.out_csv).resolve()).replace("\\", "/"), "rows": len(rows_sorted)},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

