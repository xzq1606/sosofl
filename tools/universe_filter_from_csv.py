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


def _write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fieldnames)
        wr.writeheader()
        for r in rows:
            wr.writerow({k: r.get(k, "") for k in fieldnames})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-csv", required=True)
    ap.add_argument("--out-csv", required=True)
    ap.add_argument("--max-trade-count", type=int, default=0)
    ap.add_argument("--min-return-pct", type=float, default=0.0)
    ap.add_argument("--max-avg-slippage-bps", type=float, default=0.0)
    ap.add_argument("--write-report", default="")
    args = ap.parse_args(argv)

    inp = Path(args.in_csv).resolve()
    outp = Path(args.out_csv).resolve()

    with inp.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        rd = csv.DictReader(f)
        rows = [r for r in rd if isinstance(r, dict)]

    kept = []
    dropped = []
    for r in rows:
        tc = _to_int(r.get("Trade Count", 0), 0)
        ret = _to_float(r.get("ReturnPct", 0.0), 0.0)
        slip = _to_float(r.get("Avg Slippage (bps)", 0.0), 0.0)

        ok = True
        if int(args.max_trade_count) > 0 and tc > int(args.max_trade_count):
            ok = False
        if float(args.min_return_pct) != 0.0 and ret < float(args.min_return_pct):
            ok = False
        if float(args.max_avg_slippage_bps) > 0.0 and slip > float(args.max_avg_slippage_bps):
            ok = False

        (kept if ok else dropped).append(r)

    fieldnames = list(rows[0].keys()) if rows else ["Symbol"]
    _write_csv(outp, kept, fieldnames)

    rep = {
        "in_csv": inp.as_posix(),
        "out_csv": outp.as_posix(),
        "criteria": {
            "max_trade_count": int(args.max_trade_count),
            "min_return_pct": float(args.min_return_pct),
            "max_avg_slippage_bps": float(args.max_avg_slippage_bps),
        },
        "counts": {"input": len(rows), "kept": len(kept), "dropped": len(dropped)},
        "dropped_symbols": [str(r.get("Symbol", "") or "") for r in dropped],
    }
    if str(args.write_report).strip():
        p = Path(args.write_report).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

