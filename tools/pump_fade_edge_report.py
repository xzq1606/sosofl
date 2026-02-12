from __future__ import annotations

import argparse
import csv
import json
import math
import os
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path

from src.core.data_feed import BinanceDataFeed
from tools.cost_adjusted_edge import compute_cost_adjusted_edge
from tools.pump_fade_score import compute_pump_fade_score
from tools.regime_risk_score import compute_regime_risk_score


def _now_ms() -> int:
    return int(time.time() * 1000)


def _as_dict(x: object) -> dict:
    if is_dataclass(x):
        return asdict(x)
    if isinstance(x, dict):
        return x
    return {}


def _to_f(x: object) -> float | None:
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except Exception:
        return None


def _read_symbols_csv(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    if lines[0].strip().lower() == "symbol":
        lines = lines[1:]
    return [ln.strip() for ln in lines if ln.strip()]


def _expected_short_funding_pay_rate(funding_rates: list[float]) -> float:
    if not funding_rates:
        return 0.0
    xs = [float(x) for x in funding_rates if x is not None and math.isfinite(float(x))]
    if not xs:
        return 0.0
    tail = xs[-21:] if len(xs) > 21 else xs
    pay = [max(0.0, -float(x)) for x in tail]
    return float(sum(pay) / float(len(pay))) if pay else 0.0


def analyze_symbol(symbol: str, *, days: int, interval: str, pump_lookback: int, pump_thr: float, fade_thr: float, recency_bars: int, cost_bps_roundtrip: float) -> dict:
    feed = BinanceDataFeed()
    bars = feed.fetch_history_sdk(symbol, days=int(days), interval=str(interval))

    ts: list[int] = []
    closes: list[float] = []
    highs: list[float] = []
    lows: list[float] = []
    frs: list[float] = []
    for b in bars or []:
        d = _as_dict(b)
        t = int(d.get("timestamp", 0) or 0)
        c = _to_f(d.get("perp_close", None))
        h = _to_f(d.get("perp_high", None))
        l = _to_f(d.get("perp_low", None))
        fr = _to_f(d.get("funding_rate", None))
        if t <= 0 or c is None or h is None or l is None:
            continue
        ts.append(t)
        closes.append(float(c))
        highs.append(float(h))
        lows.append(float(l))
        if fr is not None:
            frs.append(float(fr))

    pf = compute_pump_fade_score(
        closes,
        highs,
        pump_lookback=int(pump_lookback),
        pump_return_threshold=float(pump_thr),
        fade_drawdown_threshold=float(fade_thr),
        recency_bars=int(recency_bars),
    )
    rg = compute_regime_risk_score(closes, highs, lows, frs, fast_span=max(4, int(pump_lookback)), slow_span=max(12, int(pump_lookback) * 3))

    pay_rate = _expected_short_funding_pay_rate(frs)
    edge = compute_cost_adjusted_edge(
        float(pf.get("score", 0.0) or 0.0),
        float(rg.get("risk_score", 0.0) or 0.0),
        cost_bps_roundtrip=float(cost_bps_roundtrip),
        expected_short_funding_pay_rate=float(pay_rate),
        funding_periods_in_horizon=1.0,
    )

    last_ts = ts[-1] if ts else None
    last_close = closes[-1] if closes else None
    return {
        "symbol": symbol,
        "interval": interval,
        "days": int(days),
        "bars": int(len(closes)),
        "last_ts_ms": last_ts,
        "last_close": last_close,
        "pump_fade": pf,
        "regime": rg,
        "cost": {"cost_bps_roundtrip": float(cost_bps_roundtrip), "expected_short_funding_pay_rate": float(pay_rate)},
        "edge": edge,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="")
    ap.add_argument("--symbols-csv", default="")
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--interval", default="4h")
    ap.add_argument("--pump-lookback", type=int, default=12)
    ap.add_argument("--pump-threshold", type=float, default=0.12)
    ap.add_argument("--fade-threshold", type=float, default=0.12)
    ap.add_argument("--recency-bars", type=int, default=24)
    ap.add_argument("--cost-bps-roundtrip", type=float, default=8.0)
    ap.add_argument("--out-json", default="")
    ap.add_argument("--out-csv", default="")
    args = ap.parse_args()

    symbols: list[str] = []
    if str(args.symbols_csv or "").strip():
        symbols.extend(_read_symbols_csv(Path(str(args.symbols_csv)).resolve()))
    if str(args.symbols or "").strip():
        symbols.extend([s.strip() for s in str(args.symbols).split(",") if s.strip()])
    symbols = list(dict.fromkeys([s for s in symbols if str(s or "").strip()]))
    if not symbols:
        raise SystemExit("missing symbols")

    rep = {
        "ts_ms": _now_ms(),
        "schema": "pump_fade_edge_report_v1",
        "inputs": {
            "symbols": symbols,
            "days": int(args.days),
            "interval": str(args.interval),
            "pump_lookback": int(args.pump_lookback),
            "pump_threshold": float(args.pump_threshold),
            "fade_threshold": float(args.fade_threshold),
            "recency_bars": int(args.recency_bars),
            "cost_bps_roundtrip": float(args.cost_bps_roundtrip),
        },
        "results": [],
    }

    for s in symbols:
        rep["results"].append(
            analyze_symbol(
                s,
                days=int(args.days),
                interval=str(args.interval),
                pump_lookback=int(args.pump_lookback),
                pump_thr=float(args.pump_threshold),
                fade_thr=float(args.fade_threshold),
                recency_bars=int(args.recency_bars),
                cost_bps_roundtrip=float(args.cost_bps_roundtrip),
            )
        )

    rep["results"].sort(key=lambda r: float(((r.get("edge", {}) or {}).get("edge_score", 0.0) or 0.0)), reverse=True)

    out_json = str(args.out_json or "").strip()
    if out_json:
        p = Path(out_json).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    out_csv = str(args.out_csv or "").strip()
    if out_csv:
        p = Path(out_csv).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(
                f,
                fieldnames=["symbol", "edge_score", "pump_fade_score", "regime_risk_score", "pump_ret", "drawdown", "funding_pay_rate", "cost_bps_roundtrip"],
            )
            w.writeheader()
            for r in rep["results"]:
                pf = r.get("pump_fade", {}) if isinstance(r.get("pump_fade", {}), dict) else {}
                rg = r.get("regime", {}) if isinstance(r.get("regime", {}), dict) else {}
                cs = r.get("cost", {}) if isinstance(r.get("cost", {}), dict) else {}
                ed = r.get("edge", {}) if isinstance(r.get("edge", {}), dict) else {}
                w.writerow(
                    {
                        "symbol": r.get("symbol"),
                        "edge_score": ed.get("edge_score"),
                        "pump_fade_score": pf.get("score"),
                        "regime_risk_score": rg.get("risk_score"),
                        "pump_ret": pf.get("pump_ret"),
                        "drawdown": pf.get("drawdown_from_peak_high"),
                        "funding_pay_rate": cs.get("expected_short_funding_pay_rate"),
                        "cost_bps_roundtrip": cs.get("cost_bps_roundtrip"),
                    }
                )

    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

