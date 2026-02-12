from __future__ import annotations

import argparse
import csv
import json
import math
import os
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path

from binance.um_futures import UMFutures

from src.core.data_feed import BinanceDataFeed
from tools.pump_fade_signal_report import detect_pump_fade_events, _short_forward_return


def _now_ms() -> int:
    return int(time.time() * 1000)


def _as_dict(x: object) -> dict:
    if is_dataclass(x):
        return asdict(x)
    if isinstance(x, dict):
        return x
    return {}


def _to_f(x: object, default: float | None = None) -> float | None:
    try:
        return float(x)
    except Exception:
        return default


def _to_i(x: object, default: int | None = None) -> int | None:
    try:
        return int(float(x))
    except Exception:
        return default


def _split_floats(s: str) -> list[float]:
    out: list[float] = []
    for part in str(s or "").split(","):
        v = _to_f(part.strip(), None)
        if v is not None and math.isfinite(float(v)):
            out.append(float(v))
    return out


def _split_ints(s: str) -> list[int]:
    out: list[int] = []
    for part in str(s or "").split(","):
        v = _to_i(part.strip(), None)
        if v is not None:
            out.append(int(v))
    return out


def _read_symbols_csv(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    if lines[0].strip().lower() == "symbol":
        lines = lines[1:]
    return [ln.strip() for ln in lines if ln.strip()]


def _get_um_top_by_quote_volume(limit: int) -> list[str]:
    cli = UMFutures()
    info = cli.exchange_info()
    allowed = set()
    for s in info.get("symbols", []):
        if s.get("status") != "TRADING":
            continue
        if s.get("contractType") != "PERPETUAL":
            continue
        if s.get("quoteAsset") != "USDT":
            continue
        allowed.add(s.get("symbol"))
    tickers = cli.ticker_24hr_price_change()
    rows = []
    for t in tickers or []:
        sym = t.get("symbol")
        if sym not in allowed:
            continue
        try:
            qv = float(t.get("quoteVolume", 0.0))
        except Exception:
            qv = 0.0
        rows.append((sym, qv))
    rows.sort(key=lambda x: x[1], reverse=True)
    return [f"{s[:-4]}/USDT" for s, _ in rows[: max(1, int(limit))] if str(s or "").endswith("USDT")]


def _load_ohlc(symbol: str, *, days: int, interval: str) -> dict:
    feed = BinanceDataFeed()
    bars = feed.fetch_history_sdk(symbol, days=int(days), interval=str(interval))
    ts: list[int] = []
    closes: list[float] = []
    highs: list[float] = []
    lows: list[float] = []
    for b in bars or []:
        d = _as_dict(b)
        t = int(d.get("timestamp", 0) or 0)
        c = _to_f(d.get("perp_close", None), None)
        h = _to_f(d.get("perp_high", None), None)
        l = _to_f(d.get("perp_low", None), None)
        if t <= 0 or c is None or h is None or l is None:
            continue
        ts.append(t)
        closes.append(float(c))
        highs.append(float(h))
        lows.append(float(l))
    return {"symbol": symbol, "bars": int(len(closes)), "ts": ts, "close": closes, "high": highs, "low": lows}


def _is_train(i: int, n: int, train_ratio: float) -> bool:
    cut = int(float(n) * float(train_ratio))
    return int(i) < int(cut)


def _eval_paramset(
    ohlc: dict,
    *,
    pump_lookback: int,
    pump_thr: float,
    fade_lookahead: int,
    fade_thr: float,
    min_spacing: int,
    forward_horizon: int,
    train_ratio: float,
    cost_bps_roundtrip: float,
) -> dict:
    closes = ohlc["close"]
    highs = ohlc["high"]
    lows = ohlc["low"]
    events = detect_pump_fade_events(
        closes,
        highs,
        lows,
        pump_lookback=int(pump_lookback),
        pump_return_threshold=float(pump_thr),
        fade_lookahead=int(fade_lookahead),
        fade_drawdown_threshold=float(fade_thr),
        min_spacing=int(min_spacing),
    )
    train_rets: list[float] = []
    test_rets: list[float] = []
    train_net: list[float] = []
    test_net: list[float] = []
    n = int(len(closes))
    cost = float(cost_bps_roundtrip) / 10000.0
    for e in events:
        r = _short_forward_return(closes, int(e["i"]), int(forward_horizon))
        if r is not None and math.isfinite(float(r)):
            rr = float(r)
            is_tr = _is_train(int(e["i"]), n, float(train_ratio))
            if is_tr:
                train_rets.append(rr)
                train_net.append(float(rr - cost))
            else:
                test_rets.append(rr)
                test_net.append(float(rr - cost))
    train_mean = float(sum(train_rets) / len(train_rets)) if train_rets else None
    test_mean = float(sum(test_rets) / len(test_rets)) if test_rets else None
    train_mean_net = float(sum(train_net) / len(train_net)) if train_net else None
    test_mean_net = float(sum(test_net) / len(test_net)) if test_net else None
    train_win = float(sum(1 for x in train_rets if x > 0) / len(train_rets)) if train_rets else None
    test_win = float(sum(1 for x in test_rets if x > 0) / len(test_rets)) if test_rets else None
    return {
        "events_count": int(len(events)),
        "train_events": int(len(train_rets)),
        "test_events": int(len(test_rets)),
        "train_mean_ret": train_mean,
        "test_mean_ret": test_mean,
        "train_mean_ret_net": train_mean_net,
        "test_mean_ret_net": test_mean_net,
        "train_win_rate": train_win,
        "test_win_rate": test_win,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="", help="comma-separated symbols; accepts ADA/USDT or ADAUSDT")
    ap.add_argument("--symbols-csv", default="", help="CSV with header Symbol; accepts ADA/USDT format")
    ap.add_argument("--topn", type=int, default=0, help="use Binance UM top by 24h quote volume")
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--interval", default="4h")
    ap.add_argument("--pump-lookbacks", default="6,12", help="comma-separated ints")
    ap.add_argument("--pump-thresholds", default="0.15,0.20,0.25,0.30", help="comma-separated floats")
    ap.add_argument("--fade-lookaheads", default="6,12", help="comma-separated ints")
    ap.add_argument("--fade-thresholds", default="0.06,0.08,0.10,0.12", help="comma-separated floats")
    ap.add_argument("--min-spacing", type=int, default=6)
    ap.add_argument("--forward-horizons", default="6,12", help="comma-separated ints")
    ap.add_argument("--min-total-events", type=int, default=10)
    ap.add_argument("--train-ratio", type=float, default=0.7)
    ap.add_argument("--min-test-events", type=int, default=10)
    ap.add_argument("--cost-bps-roundtrip", type=float, default=8.0)
    ap.add_argument("--out-json", default="")
    ap.add_argument("--out-csv", default="")
    args = ap.parse_args()

    symbols: list[str] = []
    if str(args.symbols_csv or "").strip():
        symbols.extend(_read_symbols_csv(Path(str(args.symbols_csv)).resolve()))
    if str(args.symbols or "").strip():
        symbols.extend([s.strip() for s in str(args.symbols).split(",") if s.strip()])
    if int(args.topn) > 0:
        symbols.extend(_get_um_top_by_quote_volume(int(args.topn)))
    symbols = [str(s or "").strip() for s in symbols if str(s or "").strip()]
    symbols = list(dict.fromkeys(symbols))
    if not symbols:
        raise SystemExit("missing symbols")

    pump_lookbacks = _split_ints(str(args.pump_lookbacks))
    pump_thresholds = _split_floats(str(args.pump_thresholds))
    fade_lookaheads = _split_ints(str(args.fade_lookaheads))
    fade_thresholds = _split_floats(str(args.fade_thresholds))
    forward_horizons = _split_ints(str(args.forward_horizons))

    if not pump_lookbacks or not pump_thresholds or not fade_lookaheads or not fade_thresholds or not forward_horizons:
        raise SystemExit("invalid grid parameters")

    ohlc_list = []
    for s in symbols:
        ohlc_list.append(_load_ohlc(s, days=int(args.days), interval=str(args.interval)))

    grid_rows = []
    for plb in pump_lookbacks:
        for pthr in pump_thresholds:
            for flh in fade_lookaheads:
                for fthr in fade_thresholds:
                    for fh in forward_horizons:
                        total_events = 0
                        train_events = 0
                        test_events = 0
                        train_means = []
                        test_means = []
                        train_means_net = []
                        test_means_net = []
                        symbols_with_events = 0
                        symbols_with_test_events = 0
                        for ohlc in ohlc_list:
                            r = _eval_paramset(
                                ohlc,
                                pump_lookback=int(plb),
                                pump_thr=float(pthr),
                                fade_lookahead=int(flh),
                                fade_thr=float(fthr),
                                min_spacing=int(args.min_spacing),
                                forward_horizon=int(fh),
                                train_ratio=float(args.train_ratio),
                                cost_bps_roundtrip=float(args.cost_bps_roundtrip),
                            )
                            ec = int(r["events_count"])
                            total_events += ec
                            if ec > 0:
                                symbols_with_events += 1
                            train_events += int(r["train_events"])
                            test_events += int(r["test_events"])
                            if int(r["test_events"]) > 0:
                                symbols_with_test_events += 1
                            if r["train_mean_ret"] is not None and math.isfinite(float(r["train_mean_ret"])):
                                train_means.append(float(r["train_mean_ret"]))
                            if r["test_mean_ret"] is not None and math.isfinite(float(r["test_mean_ret"])):
                                test_means.append(float(r["test_mean_ret"]))
                            if r["train_mean_ret_net"] is not None and math.isfinite(float(r["train_mean_ret_net"])):
                                train_means_net.append(float(r["train_mean_ret_net"]))
                            if r["test_mean_ret_net"] is not None and math.isfinite(float(r["test_mean_ret_net"])):
                                test_means_net.append(float(r["test_mean_ret_net"]))

                        if total_events < int(args.min_total_events) or test_events < int(args.min_test_events):
                            continue
                        train_mean_of_means = float(sum(train_means) / len(train_means)) if train_means else None
                        test_mean_of_means = float(sum(test_means) / len(test_means)) if test_means else None
                        train_mean_of_means_net = float(sum(train_means_net) / len(train_means_net)) if train_means_net else None
                        test_mean_of_means_net = float(sum(test_means_net) / len(test_means_net)) if test_means_net else None
                        grid_rows.append(
                            {
                                "interval": str(args.interval),
                                "days": int(args.days),
                                "pump_lookback": int(plb),
                                "pump_return_threshold": float(pthr),
                                "fade_lookahead": int(flh),
                                "fade_drawdown_threshold": float(fthr),
                                "forward_horizon": int(fh),
                                "train_ratio": float(args.train_ratio),
                                "cost_bps_roundtrip": float(args.cost_bps_roundtrip),
                                "symbols": int(len(symbols)),
                                "symbols_with_events": int(symbols_with_events),
                                "symbols_with_test_events": int(symbols_with_test_events),
                                "total_events": int(total_events),
                                "train_events": int(train_events),
                                "test_events": int(test_events),
                                "train_mean_of_symbol_means": train_mean_of_means,
                                "test_mean_of_symbol_means": test_mean_of_means,
                                "train_mean_of_symbol_means_net": train_mean_of_means_net,
                                "test_mean_of_symbol_means_net": test_mean_of_means_net,
                            }
                        )

    grid_rows.sort(key=lambda r: float(r["test_mean_of_symbol_means_net"] or -1e18), reverse=True)
    rep = {
        "ts_ms": _now_ms(),
        "schema": "pump_fade_gridsearch_v1",
        "inputs": {
            "symbols": symbols,
            "days": int(args.days),
            "interval": str(args.interval),
            "pump_lookbacks": pump_lookbacks,
            "pump_thresholds": pump_thresholds,
            "fade_lookaheads": fade_lookaheads,
            "fade_thresholds": fade_thresholds,
            "min_spacing": int(args.min_spacing),
            "forward_horizons": forward_horizons,
            "min_total_events": int(args.min_total_events),
            "min_test_events": int(args.min_test_events),
            "train_ratio": float(args.train_ratio),
            "cost_bps_roundtrip": float(args.cost_bps_roundtrip),
        },
        "results": grid_rows[:200],
    }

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
                fieldnames=[
                    "interval",
                    "days",
                    "pump_lookback",
                    "pump_return_threshold",
                    "fade_lookahead",
                    "fade_drawdown_threshold",
                    "forward_horizon",
                    "train_ratio",
                    "cost_bps_roundtrip",
                    "symbols",
                    "symbols_with_events",
                    "symbols_with_test_events",
                    "total_events",
                    "train_events",
                    "test_events",
                    "train_mean_of_symbol_means",
                    "test_mean_of_symbol_means",
                    "train_mean_of_symbol_means_net",
                    "test_mean_of_symbol_means_net",
                ],
            )
            w.writeheader()
            for r in rep["results"]:
                w.writerow(r)

    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
