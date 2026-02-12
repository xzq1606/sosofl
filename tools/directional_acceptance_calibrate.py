from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _to_int(x, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return int(default)


def _percentile(xs: list[float], p: float) -> float:
    if not xs:
        return 0.0
    ys = sorted(xs)
    if len(ys) == 1:
        return float(ys[0])
    p = min(100.0, max(0.0, float(p)))
    k = (len(ys) - 1) * (p / 100.0)
    f = int(k)
    c = min(len(ys) - 1, f + 1)
    if f == c:
        return float(ys[f])
    d0 = ys[f] * (c - k)
    d1 = ys[c] * (k - f)
    return float(d0 + d1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan-csv", required=True)
    ap.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    ap.add_argument("--beta-p25-margin", type=float, default=0.05)
    ap.add_argument("--write-out", default="")
    args = ap.parse_args()

    scan_path = Path(str(args.scan_csv)).resolve()
    if not scan_path.exists():
        raise SystemExit(f"missing scan csv: {scan_path.as_posix()}")

    symbols = {s.strip() for s in str(args.symbols or "").split(",") if s.strip()}
    rows = list(csv.DictReader(scan_path.read_text(encoding="utf-8", errors="ignore").splitlines()))
    rows = [r for r in rows if isinstance(r, dict)]
    rows = [r for r in rows if str(r.get("symbol", "") or "").strip() in symbols]
    if not rows:
        raise SystemExit("no matching symbols in scan csv")

    betas = [float(r.get("beta_capture", 0.0) or 0.0) for r in rows]
    tcs = [_to_int(r.get("trade_count", 0), 0) for r in rows]
    dds = [abs(float(r.get("max_drawdown", 0.0) or 0.0)) for r in rows]

    beta_p25 = _percentile(betas, 25.0)
    beta_min = max(0.0, float(beta_p25) - abs(float(args.beta_p25_margin or 0.0)))
    tc_p75 = _percentile([float(x) for x in tcs], 75.0)
    tc_cap = int(round(float(tc_p75) * 1.2))
    dd_p75 = _percentile(dds, 75.0)

    out = {
        "source_csv": scan_path.as_posix(),
        "symbols": sorted(symbols),
        "stats": {
            "beta_p25": beta_p25,
            "trade_count_p75": tc_p75,
            "drawdown_abs_p75": dd_p75,
        },
        "recommended": {
            "min_beta_capture": beta_min,
            "max_trade_count_cap": tc_cap,
            "max_drawdown_abs": float(dd_p75),
        },
    }
    if str(args.write_out or "").strip():
        out_path = Path(str(args.write_out)).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "out": out_path.as_posix()}, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

