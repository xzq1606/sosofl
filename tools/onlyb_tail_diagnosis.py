from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class EquityPoint:
    ts: int
    equity: float


def _read_equity_snapshots(path: Path) -> list[EquityPoint]:
    out: list[EquityPoint] = []
    with path.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            try:
                ts = int(float(r.get("timestamp") or 0))
                eq = float(r.get("equity") or 0.0)
            except Exception:
                continue
            out.append(EquityPoint(ts=ts, equity=eq))
    out.sort(key=lambda x: x.ts)
    return out


def _read_trade_events(path: Path) -> dict[int, int]:
    by_ts: dict[int, int] = {}
    with path.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            try:
                ts = int(float(r.get("timestamp") or 0))
            except Exception:
                continue
            by_ts[ts] = by_ts.get(ts, 0) + 1
    return by_ts


def _max_drawdown(points: list[EquityPoint]) -> tuple[float, int | None, int | None]:
    if not points:
        return 0.0, None, None
    peak = points[0].equity
    peak_ts = points[0].ts
    min_dd = 0.0
    dd_start = None
    dd_end = None
    for p in points:
        if p.equity > peak:
            peak = p.equity
            peak_ts = p.ts
        if peak > 0:
            dd = (p.equity / peak) - 1.0
            if dd < min_dd:
                min_dd = dd
                dd_start = peak_ts
                dd_end = p.ts
    return float(min_dd), dd_start, dd_end


def _equity_drops(points: list[EquityPoint]) -> list[tuple[int, float]]:
    drops: list[tuple[int, float]] = []
    for a, b in zip(points, points[1:]):
        d = b.equity - a.equity
        if d < 0:
            drops.append((b.ts, float(d)))
    drops.sort(key=lambda x: x[1])  # most negative first
    return drops


def _loss_concentration(points: list[EquityPoint]) -> dict:
    if not points:
        return {"total_loss": 0.0}
    start = points[0].equity
    end = points[-1].equity
    total_pnl = end - start
    drops = _equity_drops(points)
    total_down = sum(d for _, d in drops) if drops else 0.0
    top1 = drops[0][1] if drops else 0.0
    top3 = sum(d for _, d in drops[:3]) if drops else 0.0
    top10 = sum(d for _, d in drops[:10]) if drops else 0.0
    denom = abs(total_down) if total_down < 0 else 0.0
    return {
        "start_equity": start,
        "end_equity": end,
        "total_pnl": total_pnl,
        "total_down_moves": total_down,
        "top1_drop": top1,
        "top3_drop": top3,
        "top10_drop": top10,
        "top1_share_of_down": (abs(top1) / denom) if denom > 0 else None,
        "top3_share_of_down": (abs(top3) / denom) if denom > 0 else None,
        "top10_share_of_down": (abs(top10) / denom) if denom > 0 else None,
        "top1_ts": drops[0][0] if drops else None,
    }


def _fmt_pct(x: float | None) -> str:
    if x is None:
        return "NA"
    return f"{x*100:.2f}%"


def _fmt_money(x: float | None) -> str:
    if x is None:
        return "NA"
    return f"{x:.2f}"


def _summarize_variant(name: str, snapshots_csv: Path, trades_csv: Path) -> dict:
    points = _read_equity_snapshots(snapshots_csv)
    trade_events = _read_trade_events(trades_csv)
    dd, dd_s, dd_e = _max_drawdown(points)
    conc = _loss_concentration(points)
    conc.update(
        {
            "name": name,
            "max_drawdown": dd,
            "dd_start_ts": dd_s,
            "dd_end_ts": dd_e,
            "trade_count": sum(trade_events.values()),
            "trade_event_count": len(trade_events),
            "max_trades_in_one_ts": max(trade_events.values()) if trade_events else 0,
        }
    )
    return conc


def main() -> int:
    ap = argparse.ArgumentParser(description="Only-B tail diagnosis (snapshot-based)")
    ap.add_argument("--symbol", required=True)
    ap.add_argument("--base-prefix", required=True, help="csv_prefix without suffix, e.g. .../ICP_USDT_123")
    ap.add_argument("--onlyb-prefix", required=True)
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()

    base_prefix = Path(str(args.base_prefix))
    onlyb_prefix = Path(str(args.onlyb_prefix))
    base = _summarize_variant(
        "base",
        snapshots_csv=Path(str(base_prefix) + "_snapshots.csv"),
        trades_csv=Path(str(base_prefix) + "_trades.csv"),
    )
    onlyb = _summarize_variant(
        "onlyB",
        snapshots_csv=Path(str(onlyb_prefix) + "_snapshots.csv"),
        trades_csv=Path(str(onlyb_prefix) + "_trades.csv"),
    )

    print(f"## {args.symbol} tail diagnosis (snapshot-based)")
    print("")
    print("| variant | return | maxDD | trade_count | trade_events | max_trades_same_ts | top1_loss_share | top3_loss_share | top10_loss_share | top1_drop_ts |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for x in (base, onlyb):
        ret = (x["end_equity"] / x["start_equity"] - 1.0) if x["start_equity"] else 0.0
        print(
            "| "
            + " | ".join(
                [
                    str(x["name"]),
                    _fmt_pct(ret),
                    _fmt_pct(x["max_drawdown"]),
                    str(x["trade_count"]),
                    str(x["trade_event_count"]),
                    str(x["max_trades_in_one_ts"]),
                    _fmt_pct(x.get("top1_share_of_down")),
                    _fmt_pct(x.get("top3_share_of_down")),
                    _fmt_pct(x.get("top10_share_of_down")),
                    str(x["top1_ts"] or "NA"),
                ]
            )
            + " |"
        )
    if args.out_json:
        out = {"symbol": args.symbol, "base": base, "onlyB": onlyb}
        Path(str(args.out_json)).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
