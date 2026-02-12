import argparse
import csv
import json
from dataclasses import dataclass
from pathlib import Path


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8", errors="ignore") or "{}")


def _write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fieldnames)
        wr.writeheader()
        for r in rows:
            wr.writerow({k: r.get(k, "") for k in fieldnames})


def _load_bundle(path: Path) -> dict:
    obj = _read_json(path)
    if not isinstance(obj, dict) or "summaries" not in obj:
        raise SystemExit(f"Not a bundle json: {path.as_posix()}")
    return obj


def _pick_summaries(bundle: dict) -> list[dict]:
    out = bundle.get("summaries")
    if isinstance(out, list):
        return [x for x in out if isinstance(x, dict)]
    return []


def _sym(s: dict) -> str:
    return str(s.get("symbol") or s.get("Symbol") or "")


def _get_float(s: dict, key: str) -> float:
    try:
        return float(s.get(key, 0.0) or 0.0)
    except Exception:
        return 0.0


@dataclass(frozen=True)
class Components:
    start_equity: float
    net_pnl: float
    net_return_pct: float
    max_dd: float
    trade_count: int
    maker_ratio: float
    price_pnl: float
    funding: float
    borrow: float
    fees_cost: float
    est_slippage_cost: float | None

    def to_dict(self) -> dict:
        return {
            "StartEquity": self.start_equity,
            "NetPnL": self.net_pnl,
            "NetReturnPct": self.net_return_pct,
            "MaxDD": self.max_dd,
            "TradeCount": self.trade_count,
            "MakerRatio": self.maker_ratio,
            "PricePnL": self.price_pnl,
            "Funding": self.funding,
            "Borrow": self.borrow,
            "FeesCost": self.fees_cost,
            "EstimatedSlippageCost": self.est_slippage_cost if self.est_slippage_cost is not None else "",
        }


def _estimate_slippage_cost_from_trades(csv_prefix: str) -> float | None:
    if not csv_prefix:
        return None
    trades_path = Path(f"{csv_prefix}_trades.csv")
    if not trades_path.exists():
        return None
    total = 0.0
    with trades_path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        rd = csv.DictReader(f)
        for r in rd:
            try:
                qty = abs(float(r.get("qty", 0.0) or 0.0))
                px = float(r.get("price", 0.0) or 0.0)
                slip = float(r.get("slippage_bps", 0.0) or 0.0)
            except Exception:
                continue
            notional = qty * px
            total += notional * (slip / 10000.0)
    return -float(total)


def _components(summary: dict) -> Components:
    start = _get_float(summary, "Start Equity")
    net_pnl = _get_float(summary, "Net PnL (Total)")
    net_ret = _get_float(summary, "Net ReturnPct")
    dd = _get_float(summary, "Max Drawdown")
    trade_count = int(_get_float(summary, "Trade Count"))
    maker_ratio = _get_float(summary, "Maker Ratio")

    price_pnl = _get_float(summary, "Price PnL")
    funding = _get_float(summary, "Total Funding")
    borrow = _get_float(summary, "Total Borrow")
    fees = _get_float(summary, "Total Fees")
    fees_cost = -fees

    est_slip = _estimate_slippage_cost_from_trades(str(summary.get("csv_prefix") or "").strip())

    return Components(
        start_equity=start,
        net_pnl=net_pnl,
        net_return_pct=net_ret,
        max_dd=dd,
        trade_count=trade_count,
        maker_ratio=maker_ratio,
        price_pnl=price_pnl,
        funding=funding,
        borrow=borrow,
        fees_cost=fees_cost,
        est_slippage_cost=est_slip,
    )


def _delta(a: float | None, b: float | None) -> float | str:
    if a is None or b is None:
        return ""
    return float(b) - float(a)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--before", required=True, help="bundle_*.json")
    ap.add_argument("--after", default="", help="bundle_*.json")
    ap.add_argument("--out-dir", default="")
    args = ap.parse_args(argv)

    before_path = Path(args.before).resolve()
    after_path = Path(args.after).resolve() if str(args.after).strip() else None
    before = _load_bundle(before_path)
    after = _load_bundle(after_path) if after_path is not None else None

    out_dir = Path(args.out_dir).resolve() if str(args.out_dir).strip() else before_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    before_map = {_sym(s): _components(s) for s in _pick_summaries(before)}
    after_map = {_sym(s): _components(s) for s in _pick_summaries(after)} if after is not None else {}

    syms = sorted(set(before_map.keys()) | set(after_map.keys()))
    rows = []
    for sym in syms:
        b = before_map.get(sym)
        a = after_map.get(sym)
        row = {"Symbol": sym}
        for prefix, comp in [("Before", b), ("After", a)]:
            if comp is None:
                continue
            for k, v in comp.to_dict().items():
                row[f"{prefix}.{k}"] = v
        for k in [
            "NetPnL",
            "NetReturnPct",
            "MaxDD",
            "TradeCount",
            "MakerRatio",
            "PricePnL",
            "Funding",
            "Borrow",
            "FeesCost",
            "EstimatedSlippageCost",
        ]:
            bv = b.to_dict().get(k, "") if b is not None else ""
            av = a.to_dict().get(k, "") if a is not None else ""
            if isinstance(bv, (int, float)) and isinstance(av, (int, float)):
                row[f"Delta.{k}"] = float(av) - float(bv)
            else:
                row[f"Delta.{k}"] = ""
        rows.append(row)

    fieldnames = ["Symbol"]
    keys = [
        "StartEquity",
        "NetPnL",
        "NetReturnPct",
        "MaxDD",
        "TradeCount",
        "MakerRatio",
        "PricePnL",
        "Funding",
        "Borrow",
        "FeesCost",
        "EstimatedSlippageCost",
    ]
    for p in ["Before", "After"]:
        for k in keys:
            fieldnames.append(f"{p}.{k}")
    for k in keys[1:]:
        fieldnames.append(f"Delta.{k}")

    out_csv = out_dir / "trendshort_attribution_compare.csv"
    _write_csv(out_csv, rows, fieldnames)
    payload = {
        "before": before_path.as_posix(),
        "after": after_path.as_posix() if after_path is not None else "",
        "out_csv": out_csv.as_posix(),
        "symbols": syms,
    }
    _write_json(out_dir / "trendshort_attribution_compare.json", payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

