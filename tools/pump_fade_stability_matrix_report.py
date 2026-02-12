from __future__ import annotations

import argparse
import csv
import json
import math
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path

from binance.um_futures import UMFutures

from src.core.backtest_engine import BacktestEngine
from src.core.data_feed import BinanceDataFeed
from src.strategies.pump_fade_short import PumpFadeShortConfig, PumpFadeShortStrategy


def _now_ms() -> int:
    return int(time.time() * 1000)


def _as_dict(x: object) -> dict:
    if is_dataclass(x):
        return asdict(x)
    if isinstance(x, dict):
        return x
    return {}


def _to_f(x: object, default: float = 0.0) -> float:
    try:
        v = float(x)
        return float(v) if math.isfinite(v) else float(default)
    except Exception:
        return float(default)


def _split_floats(s: str) -> list[float]:
    out: list[float] = []
    for part in str(s or "").split(","):
        try:
            v = float(part.strip())
        except Exception:
            continue
        if math.isfinite(v):
            out.append(float(v))
    return out


def _split_ints(s: str) -> list[int]:
    out: list[int] = []
    for part in str(s or "").split(","):
        try:
            v = int(float(part.strip()))
        except Exception:
            continue
        out.append(int(v))
    return out


def _atr_pct_tail(highs: list[float], lows: list[float], closes: list[float], window: int) -> float | None:
    n = min(len(highs), len(lows), len(closes))
    if n < max(3, int(window) + 1):
        return None
    trs: list[float] = []
    for i in range(1, n):
        h = float(highs[i])
        l = float(lows[i])
        pc = float(closes[i - 1])
        tr = max(h - l, abs(h - pc), abs(l - pc))
        trs.append(float(tr))
    w = max(2, int(window))
    tail = trs[-w:] if len(trs) >= w else trs
    if not tail:
        return None
    atr = float(sum(tail) / float(len(tail)))
    c = float(closes[-1])
    if c <= 0:
        return None
    return float(atr / c)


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
    out = []
    for s, _ in rows[: max(1, int(limit))]:
        if str(s or "").endswith("USDT"):
            out.append(f"{s[:-4]}/USDT")
        else:
            out.append(str(s))
    return out


def _fetch_ohlc(feed: BinanceDataFeed, symbol: str, *, days: int, interval: str) -> dict:
    bars = feed.fetch_history_sdk(symbol, days=int(days), interval=str(interval))
    closes: list[float] = []
    highs: list[float] = []
    lows: list[float] = []
    for b in bars or []:
        d = _as_dict(b)
        c = d.get("perp_close", None)
        h = d.get("perp_high", None)
        l = d.get("perp_low", None)
        if c is None or h is None or l is None:
            continue
        try:
            cc = float(c)
            hh = float(h)
            ll = float(l)
        except Exception:
            continue
        if not (math.isfinite(cc) and math.isfinite(hh) and math.isfinite(ll)):
            continue
        closes.append(cc)
        highs.append(hh)
        lows.append(ll)
    return {"symbol": str(symbol), "bars": int(len(closes)), "closes": closes, "highs": highs, "lows": lows, "raw": bars}


def _slice_data(data: list, start_i: int, end_i: int) -> list:
    start_i = max(0, int(start_i))
    end_i = min(len(data), int(end_i))
    if end_i <= start_i:
        return []
    return data[start_i:end_i]


def _report_to_dict(df) -> dict:
    try:
        if df is None or getattr(df, "empty", False):
            return {}
        row = df.iloc[0].to_dict()
        return {str(k): row[k] for k in row}
    except Exception:
        return {}


def _run_backtest(
    symbol: str,
    data: list,
    cfg: PumpFadeShortConfig,
    *,
    dynamic_execution: bool,
    fee_bps_add: float,
    slippage_bps_add: float,
    stop_bps_sim: float,
) -> dict:
    strat = PumpFadeShortStrategy(cfg)
    engine = BacktestEngine(
        strat,
        initial_cash=float(cfg.max_capital),
        dynamic_execution=bool(dynamic_execution),
        fee_bps_add=float(fee_bps_add),
        slippage_bps_add=float(slippage_bps_add),
        execution_seed=f"pump_fade_matrix_{symbol}",
        stop_bps_sim=float(stop_bps_sim or 0.0),
    )
    engine.run(data)
    rep = _report_to_dict(engine.accountant.generate_report())
    rep["StopEvents"] = len(getattr(engine, "stop_events", []) or [])
    return rep


def _aggregate_metric(xs: list[float]) -> dict:
    ys = [float(x) for x in xs if x is not None and math.isfinite(float(x))]
    if not ys:
        return {"mean": None, "median": None}
    ys_sorted = sorted(ys)
    n = len(ys_sorted)
    med = ys_sorted[n // 2] if (n % 2 == 1) else float((ys_sorted[n // 2 - 1] + ys_sorted[n // 2]) / 2.0)
    return {"mean": float(sum(ys_sorted) / float(n)), "median": float(med)}


def _to_int(x: object, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return int(default)


def _fold_eval_symbol(
    symbol: str,
    data: list,
    cfg: PumpFadeShortConfig,
    *,
    folds: int,
    dynamic_execution: bool,
    fee_bps_add: float,
    slippage_bps_add: float,
    stop_bps_sim: float,
) -> dict:
    n = len(data)
    if n < 240:
        return {"symbol": symbol, "bars": int(n), "folds": [], "summary": {}}
    folds = max(3, int(folds))
    fold_size = max(40, n // folds)
    fold_rows = []
    test_returns = []
    test_dds = []
    test_trades = []
    for k in range(folds - 1):
        end_train = int((k + 1) * fold_size)
        end_test = int((k + 2) * fold_size)
        if end_test > n:
            break
        tr = _slice_data(data, 0, end_train)
        te = _slice_data(data, end_train, end_test)
        if len(tr) < 120 or len(te) < 60:
            continue
        rep_te = _run_backtest(
            symbol,
            te,
            cfg,
            dynamic_execution=bool(dynamic_execution),
            fee_bps_add=float(fee_bps_add),
            slippage_bps_add=float(slippage_bps_add),
            stop_bps_sim=float(stop_bps_sim),
        )
        fold_rows.append({"symbol": symbol, "fold": int(k), "test": rep_te})
        test_returns.append(_to_f(rep_te.get("Net ReturnPct", 0.0), 0.0))
        test_dds.append(abs(_to_f(rep_te.get("Max Drawdown", 0.0), 0.0)))
        test_trades.append(_to_int(rep_te.get("Trade Count", 0), 0))

    mean_ret = _aggregate_metric(test_returns)
    mean_dd = _aggregate_metric(test_dds)
    mean_trades = _aggregate_metric([float(x) for x in test_trades])
    pnl_to_dd = 0.0
    if mean_ret["mean"] is not None and mean_dd["mean"] is not None and float(mean_dd["mean"] or 0.0) > 1e-12:
        pnl_to_dd = float(float(mean_ret["mean"]) / float(mean_dd["mean"]))
    return {
        "symbol": symbol,
        "bars": int(n),
        "folds": fold_rows,
        "summary": {
            "test_samples": int(len(test_returns)),
            "test_mean_return": mean_ret,
            "test_mean_abs_dd": mean_dd,
            "test_mean_trade_count": mean_trades,
            "test_mean_pnl_to_dd": pnl_to_dd,
        },
    }


def build_report(
    *,
    topn: int,
    high_vol_n: int,
    high_vol_source_mult: int,
    days: int,
    intervals: list[str],
    folds: int,
    dynamic_execution: bool,
    stop_bps_sim: float,
    pump_lookback: int,
    pump_threshold: float,
    fade_threshold: float,
    score_threshold: float,
    hold_bars: int,
    recency_bars: int,
    leverage: float,
    cost_levels: list[float],
) -> dict:
    if not intervals:
        raise ValueError("missing intervals")
    if not cost_levels:
        raise ValueError("missing cost levels")

    topn = max(1, int(topn))
    high_vol_n = max(0, int(high_vol_n))
    source_mult = max(1, int(high_vol_source_mult))
    source_n = max(topn, high_vol_n) * source_mult

    rep = {
        "ts_ms": _now_ms(),
        "schema": "pump_fade_stability_matrix_v1",
        "inputs": {
            "topn": topn,
            "high_vol_n": high_vol_n,
            "high_vol_source_mult": source_mult,
            "days": int(days),
            "intervals": intervals,
            "folds": int(folds),
            "dynamic_execution": bool(dynamic_execution),
            "stop_bps_sim": float(stop_bps_sim),
            "pump_lookback": int(pump_lookback),
            "pump_threshold": float(pump_threshold),
            "fade_threshold": float(fade_threshold),
            "score_threshold": float(score_threshold),
            "hold_bars": int(hold_bars),
            "recency_bars": int(recency_bars),
            "leverage": float(leverage),
            "cost_levels": [float(x) for x in cost_levels],
        },
        "universes": {},
        "matrix": [],
    }

    base_syms = _get_um_top_by_quote_volume(int(source_n))
    rep["universes"]["top_volume"] = base_syms[:topn]

    feed = BinanceDataFeed()
    if high_vol_n > 0:
        vols = []
        for s in base_syms:
            d = _fetch_ohlc(feed, s, days=min(int(days), 120), interval=str(intervals[0]))
            atrp = _atr_pct_tail(d["highs"], d["lows"], d["closes"], window=30)
            vols.append((s, float(atrp or 0.0)))
        vols.sort(key=lambda x: x[1], reverse=True)
        rep["universes"]["high_vol"] = [s for s, _ in vols[:high_vol_n]]
    else:
        rep["universes"]["high_vol"] = []

    universe_defs = [
        {"name": "top_volume", "symbols": rep["universes"]["top_volume"]},
        {"name": "high_vol", "symbols": rep["universes"]["high_vol"]},
    ]

    for interval in intervals:
        for u in universe_defs:
            symbols = [str(s) for s in (u.get("symbols") or []) if str(s or "").strip()]
            if not symbols:
                continue
            all_data: dict[str, list] = {}
            for s in symbols:
                all_data[s] = feed.fetch_history_sdk(s, days=int(days), interval=str(interval))
            for cost_bps in cost_levels:
                fee_bps_add = float(cost_bps) * 0.5
                slip_bps_add = float(cost_bps) * 0.5
                cfgs = {}
                for s in symbols:
                    cfgs[s] = PumpFadeShortConfig(
                        symbol=str(s),
                        pump_lookback=int(pump_lookback),
                        pump_return_threshold=float(pump_threshold),
                        fade_drawdown_threshold=float(fade_threshold),
                        recency_bars=int(recency_bars),
                        score_threshold=float(score_threshold),
                        hold_bars=int(hold_bars),
                        max_capital=10000.0,
                        leverage=float(leverage),
                    )
                sym_rows = []
                agg_returns = []
                agg_dds = []
                agg_pnl_to_dd = []
                for s in symbols:
                    row = _fold_eval_symbol(
                        s,
                        all_data.get(s) or [],
                        cfgs[s],
                        folds=int(folds),
                        dynamic_execution=bool(dynamic_execution),
                        fee_bps_add=float(fee_bps_add),
                        slippage_bps_add=float(slip_bps_add),
                        stop_bps_sim=float(stop_bps_sim),
                    )
                    sym_rows.append(row)
                    summ = row.get("summary", {}) if isinstance(row.get("summary", {}), dict) else {}
                    mr = (summ.get("test_mean_return", {}) or {}).get("mean", None)
                    mdd = (summ.get("test_mean_abs_dd", {}) or {}).get("mean", None)
                    pdd = summ.get("test_mean_pnl_to_dd", None)
                    if mr is not None:
                        agg_returns.append(float(mr))
                    if mdd is not None:
                        agg_dds.append(float(mdd))
                    if pdd is not None:
                        agg_pnl_to_dd.append(float(pdd))
                rep["matrix"].append(
                    {
                        "interval": str(interval),
                        "universe": str(u.get("name")),
                        "symbols": int(len(symbols)),
                        "cost_bps_roundtrip": float(cost_bps),
                        "dynamic_execution": bool(dynamic_execution),
                        "stop_bps_sim": float(stop_bps_sim),
                        "aggregate": {
                            "test_mean_return": _aggregate_metric(agg_returns),
                            "test_mean_abs_dd": _aggregate_metric(agg_dds),
                            "test_mean_pnl_to_dd": _aggregate_metric(agg_pnl_to_dd),
                            "symbols_with_samples": int(sum(1 for r in sym_rows if int(((r.get("summary", {}) or {}).get("test_samples", 0) or 0)) > 0)),
                        },
                        "per_symbol": sym_rows,
                    }
                )

    return rep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--topn", type=int, default=30)
    ap.add_argument("--high-vol-n", type=int, default=20)
    ap.add_argument("--high-vol-source-mult", type=int, default=4)
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--intervals", default="4h,1d")
    ap.add_argument("--folds", type=int, default=6)
    ap.add_argument("--dynamic-execution", action="store_true")
    ap.add_argument("--stop-bps-sim", type=float, default=0.0)
    ap.add_argument("--pump-lookback", type=int, default=12)
    ap.add_argument("--pump-threshold", type=float, default=0.12)
    ap.add_argument("--fade-threshold", type=float, default=0.12)
    ap.add_argument("--score-threshold", type=float, default=60.0)
    ap.add_argument("--hold-bars", type=int, default=12)
    ap.add_argument("--recency-bars", type=int, default=24)
    ap.add_argument("--leverage", type=float, default=1.0)
    ap.add_argument("--cost-levels", default="8,12,20", help="round-trip bps levels; mapped to fee_bps_add+slippage_bps_add")
    ap.add_argument("--out-json", default="")
    ap.add_argument("--out-csv", default="")
    args = ap.parse_args()

    intervals = [s.strip() for s in str(args.intervals or "").split(",") if s.strip()]
    if not intervals:
        raise SystemExit("missing intervals")
    cost_levels = _split_floats(str(args.cost_levels))
    if not cost_levels:
        raise SystemExit("missing cost levels")

    rep = build_report(
        topn=int(args.topn),
        high_vol_n=int(args.high_vol_n),
        high_vol_source_mult=int(args.high_vol_source_mult),
        days=int(args.days),
        intervals=intervals,
        folds=int(args.folds),
        dynamic_execution=bool(args.dynamic_execution),
        stop_bps_sim=float(args.stop_bps_sim),
        pump_lookback=int(args.pump_lookback),
        pump_threshold=float(args.pump_threshold),
        fade_threshold=float(args.fade_threshold),
        score_threshold=float(args.score_threshold),
        hold_bars=int(args.hold_bars),
        recency_bars=int(args.recency_bars),
        leverage=float(args.leverage),
        cost_levels=cost_levels,
    )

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
                    "universe",
                    "cost_bps_roundtrip",
                    "symbols",
                    "symbols_with_samples",
                    "test_mean_return_mean",
                    "test_mean_return_median",
                    "test_mean_abs_dd_mean",
                    "test_mean_abs_dd_median",
                    "test_mean_pnl_to_dd_mean",
                    "test_mean_pnl_to_dd_median",
                ],
            )
            w.writeheader()
            for row in rep["matrix"]:
                agg = row.get("aggregate", {}) if isinstance(row.get("aggregate", {}), dict) else {}
                r0 = agg.get("test_mean_return", {}) if isinstance(agg.get("test_mean_return", {}), dict) else {}
                d0 = agg.get("test_mean_abs_dd", {}) if isinstance(agg.get("test_mean_abs_dd", {}), dict) else {}
                p0 = agg.get("test_mean_pnl_to_dd", {}) if isinstance(agg.get("test_mean_pnl_to_dd", {}), dict) else {}
                w.writerow(
                    {
                        "interval": row.get("interval"),
                        "universe": row.get("universe"),
                        "cost_bps_roundtrip": row.get("cost_bps_roundtrip"),
                        "symbols": row.get("symbols"),
                        "symbols_with_samples": agg.get("symbols_with_samples"),
                        "test_mean_return_mean": r0.get("mean"),
                        "test_mean_return_median": r0.get("median"),
                        "test_mean_abs_dd_mean": d0.get("mean"),
                        "test_mean_abs_dd_median": d0.get("median"),
                        "test_mean_pnl_to_dd_mean": p0.get("mean"),
                        "test_mean_pnl_to_dd_median": p0.get("median"),
                    }
                )

    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
