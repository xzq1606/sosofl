from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Row:
    symbol: str
    base_return_pct: float
    onlyb_return_pct: float
    delta_onlyb_pct: float
    base_trade_count: int
    onlyb_trade_count: int


def _read_bundle(path: Path) -> dict:
    obj = json.loads(path.read_text(encoding="utf-8"))
    by_symbol: dict[str, dict] = {}
    for s in obj.get("summaries", []) or []:
        sym = str(s.get("symbol", "") or "")
        if sym:
            by_symbol[sym] = s
    return {"aggregate": obj.get("aggregate", {}), "by_symbol": by_symbol}


def _f(s: dict, k: str) -> float:
    try:
        return float(s.get(k, 0.0) or 0.0)
    except Exception:
        return 0.0


def _i(s: dict, k: str) -> int:
    try:
        return int(s.get(k, 0) or 0)
    except Exception:
        return 0


def _load_diff_csv(path: Path) -> list[Row]:
    rows: list[Row] = []
    with path.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            sym = str(r.get("Symbol", "") or "")
            if not sym:
                continue
            base_r = float(r.get("base") or 0.0)
            onlyb_r = float(r.get("onlyB") or 0.0)
            d = float(r.get("d_onlyB") or 0.0)
            tc_base = int(float(r.get("tc_base") or 0))
            tc_onlyb = int(float(r.get("tc_onlyB") or 0))
            rows.append(
                Row(
                    symbol=sym,
                    base_return_pct=base_r,
                    onlyb_return_pct=onlyb_r,
                    delta_onlyb_pct=d,
                    base_trade_count=tc_base,
                    onlyb_trade_count=tc_onlyb,
                )
            )
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--diff-csv", required=True)
    ap.add_argument("--base-bundle", required=True)
    ap.add_argument("--onlyb-bundle", required=True)
    ap.add_argument("--topn", type=int, default=5)
    args = ap.parse_args()

    diff_csv = Path(str(args.diff_csv)).resolve()
    base_bundle = Path(str(args.base_bundle)).resolve()
    onlyb_bundle = Path(str(args.onlyb_bundle)).resolve()

    base = _read_bundle(base_bundle)
    onlyb = _read_bundle(onlyb_bundle)

    rows = _load_diff_csv(diff_csv)
    rows = sorted(rows, key=lambda r: r.onlyb_return_pct)[: max(1, int(args.topn))]

    print("| Symbol | base ReturnPct | onlyB ReturnPct | ΔonlyB | base TC | onlyB TC | ΔTC | base Funding | onlyB Funding | base Fees | onlyB Fees | base Slip(bps) | onlyB Slip(bps) | base DD | onlyB DD |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in rows:
        b = base["by_symbol"].get(r.symbol, {})
        o = onlyb["by_symbol"].get(r.symbol, {})
        line = [
            r.symbol,
            f"{_f(b, 'Net ReturnPct')*100:.3f}%",
            f"{_f(o, 'Net ReturnPct')*100:.3f}%",
            f"{(_f(o, 'Net ReturnPct')-_f(b, 'Net ReturnPct'))*100:.3f}%",
            str(_i(b, "Trade Count")),
            str(_i(o, "Trade Count")),
            str(_i(o, "Trade Count") - _i(b, "Trade Count")),
            f"{_f(b, 'Total Funding'):.2f}",
            f"{_f(o, 'Total Funding'):.2f}",
            f"{_f(b, 'Total Fees'):.2f}",
            f"{_f(o, 'Total Fees'):.2f}",
            f"{_f(b, 'Avg Slippage (bps)'):.3f}",
            f"{_f(o, 'Avg Slippage (bps)'):.3f}",
            f"{_f(b, 'Max Drawdown')*100:.3f}%",
            f"{_f(o, 'Max Drawdown')*100:.3f}%",
        ]
        print("| " + " | ".join(line) + " |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

