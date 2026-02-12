import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
if "src" in sys.modules:
    m = sys.modules.get("src")
    p = getattr(m, "__file__", "") or ""
    if "quant-system" in p.replace("\\", "/"):
        del sys.modules["src"]

import os
import csv
import time
import json
import re
from typing import List, Tuple

import pandas as pd

from binance.um_futures import UMFutures
from src.core.backtest_engine import BacktestEngine
from src.core.data_feed import BinanceDataFeed
from src.strategies.trend_short import TrendShortStrategy, TrendShortConfig


def _to_slash_symbol(um_symbol: str) -> str:
    if um_symbol.endswith("USDT"):
        return f"{um_symbol[:-4]}/USDT"
    return um_symbol


def _is_valid_um_symbol(sym: str) -> bool:
    s = str(sym or "").strip().upper()
    return bool(re.fullmatch(r"[A-Z0-9]{2,30}USDT", s))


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


def _load_trendshort_filter() -> dict:
    try:
        p = os.environ.get("TREND_SHORT_UNIVERSE_FILTER", "").strip()
        if not p:
            return {}
        fp = Path(p)
        if not fp.is_absolute():
            fp = Path(__file__).resolve().parent / fp
        if not fp.exists():
            return {}
        obj = json.loads(fp.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _apply_trendshort_filter(df: pd.DataFrame) -> pd.DataFrame:
    cfg = _load_trendshort_filter()
    flt = cfg.get("filters", {}) if isinstance(cfg.get("filters", {}), dict) else {}
    max_tc = _to_int(flt.get("max_trade_count_90d", 0), 0)
    max_slip = _to_float(flt.get("max_avg_slippage_bps", 0.0), 0.0)
    out = df
    if out is None or out.empty:
        return out
    if max_tc > 0 and "Trade Count" in out.columns:
        out = out[out["Trade Count"].apply(lambda v: _to_int(v, 0) <= max_tc)]
    if max_slip > 0 and "Avg Slippage (bps)" in out.columns:
        out = out[out["Avg Slippage (bps)"].apply(lambda v: _to_float(v, 0.0) <= max_slip)]
    return out


def _load_pump_fade_signal_df() -> pd.DataFrame | None:
    try:
        p = str(os.environ.get("PUMP_FADE_SIGNAL_CSV", "") or "").strip()
        if not p:
            return None
        fp = Path(p)
        if not fp.is_absolute():
            fp = Path(__file__).resolve().parent / fp
        if not fp.exists():
            return None
        sig = pd.read_csv(fp)
        if sig is None or sig.empty:
            return None
        if "symbol" not in sig.columns:
            return None
        out = pd.DataFrame()
        out["Symbol"] = sig["symbol"].astype(str)
        out["PumpFadeEvents"] = pd.to_numeric(sig.get("events_count", 0), errors="coerce").fillna(0).astype(int)
        out["PumpFadeShortMean"] = pd.to_numeric(sig.get("short_forward_return_mean", None), errors="coerce")
        out["PumpFadeShortMedian"] = pd.to_numeric(sig.get("short_forward_return_median", None), errors="coerce")
        out["PumpFadeShortSharpe"] = pd.to_numeric(sig.get("short_forward_return_sharpe", None), errors="coerce")
        out["PumpFadeShortWinRate"] = pd.to_numeric(sig.get("short_forward_return_win_rate", None), errors="coerce")
        return out
    except Exception:
        return None


def _load_pump_fade_edge_df() -> pd.DataFrame | None:
    try:
        p = str(os.environ.get("PUMP_FADE_EDGE_CSV", "") or "").strip()
        if not p:
            return None
        fp = Path(p)
        if not fp.is_absolute():
            fp = Path(__file__).resolve().parent / fp
        if not fp.exists():
            return None
        sig = pd.read_csv(fp)
        if sig is None or sig.empty:
            return None
        if "symbol" not in sig.columns:
            return None
        out = pd.DataFrame()
        out["Symbol"] = sig["symbol"].astype(str)
        out["PumpFadeEdgeScore"] = pd.to_numeric(sig.get("edge_score", None), errors="coerce")
        out["PumpFadeScore"] = pd.to_numeric(sig.get("pump_fade_score", None), errors="coerce")
        out["RegimeRiskScore"] = pd.to_numeric(sig.get("regime_risk_score", None), errors="coerce")
        out["PumpFadeFundingPayRate"] = pd.to_numeric(sig.get("funding_pay_rate", None), errors="coerce")
        out["PumpFadeEdgeCostBps"] = pd.to_numeric(sig.get("cost_bps_roundtrip", None), errors="coerce")
        return out
    except Exception:
        return None


def _maybe_generate_pump_fade_signal_csv(symbols: list[str], output_dir: str) -> str:
    enabled = str(os.environ.get("PUMP_FADE_AUTORUN", "") or "").strip().upper() in {"1", "TRUE", "YES", "Y"}
    if not enabled:
        return ""
    p = str(os.environ.get("PUMP_FADE_SIGNAL_CSV", "") or "").strip()
    if p:
        fp = Path(p)
        if not fp.is_absolute():
            fp = Path(__file__).resolve().parent / fp
        if fp.exists():
            return str(fp.resolve()).replace("\\", "/")
    try:
        from tools.pump_fade_signal_report import analyze_symbol
    except Exception:
        return ""
    try:
        days = int(float(os.environ.get("PUMP_FADE_DAYS", "365") or 365))
    except Exception:
        days = 365
    interval = str(os.environ.get("PUMP_FADE_INTERVAL", "4h") or "4h").strip() or "4h"
    pump_lookback = int(float(os.environ.get("PUMP_FADE_PUMP_LOOKBACK", "6") or 6))
    pump_thr = float(os.environ.get("PUMP_FADE_PUMP_RETURN_THRESHOLD", "0.25") or 0.25)
    fade_lookahead = int(float(os.environ.get("PUMP_FADE_FADE_LOOKAHEAD", "6") or 6))
    fade_thr = float(os.environ.get("PUMP_FADE_FADE_DRAWDOWN_THRESHOLD", "0.10") or 0.10)
    min_spacing = int(float(os.environ.get("PUMP_FADE_MIN_SPACING", "6") or 6))
    fwd = int(float(os.environ.get("PUMP_FADE_FORWARD_HORIZON", "6") or 6))

    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    out_csv = out_root / f"pump_fade_signal_{interval}_{days}d.csv"
    rows = []
    for s in symbols:
        r = analyze_symbol(
            s,
            days=int(days),
            interval=str(interval),
            pump_lookback=int(pump_lookback),
            pump_return_threshold=float(pump_thr),
            fade_lookahead=int(fade_lookahead),
            fade_drawdown_threshold=float(fade_thr),
            min_spacing=int(min_spacing),
            forward_horizon=int(fwd),
        )
        ev = r.get("events", {}) if isinstance(r.get("events", {}), dict) else {}
        rows.append(
            {
                "symbol": r.get("symbol"),
                "interval": r.get("interval"),
                "days": r.get("days"),
                "bars": r.get("bars"),
                "events_count": ev.get("count"),
                "short_forward_return_mean": ev.get("short_forward_return_mean"),
                "short_forward_return_median": ev.get("short_forward_return_median"),
                "short_forward_return_sharpe": ev.get("short_forward_return_sharpe"),
                "short_forward_return_win_rate": ev.get("short_forward_return_win_rate"),
            }
        )
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=[
                "symbol",
                "interval",
                "days",
                "bars",
                "events_count",
                "short_forward_return_mean",
                "short_forward_return_median",
                "short_forward_return_sharpe",
                "short_forward_return_win_rate",
            ],
        )
        w.writeheader()
        for r in rows:
            w.writerow(r)
    os.environ["PUMP_FADE_SIGNAL_CSV"] = str(out_csv.resolve()).replace("\\", "/")
    return os.environ["PUMP_FADE_SIGNAL_CSV"]


def _maybe_generate_pump_fade_edge_csv(symbols: list[str], output_dir: str) -> str:
    enabled = str(os.environ.get("PUMP_FADE_EDGE_AUTORUN", "") or "").strip().upper() in {"1", "TRUE", "YES", "Y"}
    if not enabled:
        return ""
    p = str(os.environ.get("PUMP_FADE_EDGE_CSV", "") or "").strip()
    if p:
        fp = Path(p)
        if not fp.is_absolute():
            fp = Path(__file__).resolve().parent / fp
        if fp.exists():
            return str(fp.resolve()).replace("\\", "/")
    try:
        from tools.pump_fade_edge_report import analyze_symbol
    except Exception:
        return ""
    try:
        days = int(float(os.environ.get("PUMP_FADE_EDGE_DAYS", "60") or 60))
    except Exception:
        days = 60
    interval = str(os.environ.get("PUMP_FADE_EDGE_INTERVAL", "4h") or "4h").strip() or "4h"
    pump_lookback = int(float(os.environ.get("PUMP_FADE_EDGE_PUMP_LOOKBACK", "12") or 12))
    pump_thr = float(os.environ.get("PUMP_FADE_EDGE_PUMP_THRESHOLD", "0.12") or 0.12)
    fade_thr = float(os.environ.get("PUMP_FADE_EDGE_FADE_THRESHOLD", "0.12") or 0.12)
    recency_bars = int(float(os.environ.get("PUMP_FADE_EDGE_RECENCY_BARS", "24") or 24))
    cost_bps = float(os.environ.get("PUMP_FADE_EDGE_COST_BPS", "8") or 8)

    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    out_csv = out_root / f"pump_fade_edge_{interval}_{days}d.csv"
    rows = []
    for s in symbols:
        r = analyze_symbol(
            s,
            days=int(days),
            interval=str(interval),
            pump_lookback=int(pump_lookback),
            pump_thr=float(pump_thr),
            fade_thr=float(fade_thr),
            recency_bars=int(recency_bars),
            cost_bps_roundtrip=float(cost_bps),
        )
        pf = r.get("pump_fade", {}) if isinstance(r.get("pump_fade", {}), dict) else {}
        rg = r.get("regime", {}) if isinstance(r.get("regime", {}), dict) else {}
        cs = r.get("cost", {}) if isinstance(r.get("cost", {}), dict) else {}
        ed = r.get("edge", {}) if isinstance(r.get("edge", {}), dict) else {}
        rows.append(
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
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["symbol", "edge_score", "pump_fade_score", "regime_risk_score", "pump_ret", "drawdown", "funding_pay_rate", "cost_bps_roundtrip"],
        )
        w.writeheader()
        for r in rows:
            w.writerow(r)
    os.environ["PUMP_FADE_EDGE_CSV"] = str(out_csv.resolve()).replace("\\", "/")
    return os.environ["PUMP_FADE_EDGE_CSV"]


def get_um_perp_universe_top_by_quote_volume(limit: int = 20) -> List[Tuple[str, float]]:
    client = UMFutures()
    info = client.exchange_info()
    allowed = set()
    for s in info.get("symbols", []):
        if s.get("status") != "TRADING":
            continue
        if s.get("contractType") != "PERPETUAL":
            continue
        if s.get("quoteAsset") != "USDT":
            continue
        sym = s.get("symbol")
        if not _is_valid_um_symbol(sym):
            continue
        allowed.add(sym)

    tickers = client.ticker_24hr_price_change()
    rows = []
    for t in tickers:
        sym = t.get("symbol")
        if not _is_valid_um_symbol(sym):
            continue
        if sym not in allowed:
            continue
        try:
            qv = float(t.get("quoteVolume", 0.0))
        except Exception:
            qv = 0.0
        rows.append((sym, qv))

    rows.sort(key=lambda x: x[1], reverse=True)
    return rows[:limit]


def run_symbol(symbol: str, days: int, execution_mode: str) -> pd.DataFrame:
    feed = BinanceDataFeed()
    try:
        data = feed.fetch_history_sdk(symbol, days=days)
    except Exception:
        return pd.DataFrame()
    if not data:
        return pd.DataFrame()

    cfg = TrendShortConfig(
        symbol=symbol,
        fast_window=24,
        slow_window=72,
        atr_window=48,
        atr_stop_mult=3.0,
        max_capital=10000.0,
        leverage=1.0,
        min_hold_hours=8,
        max_funding_pay_rate=0.00005,
        trade_only_on_funding_time=False,
    )
    strat = TrendShortStrategy(cfg)
    fee_bps_add = float(os.environ.get("COST_STRESS_FEE_BPS", "0") or 0.0)
    slip_bps_add = float(os.environ.get("COST_STRESS_SLIPPAGE_BPS", "0") or 0.0)
    stress_on = (abs(fee_bps_add) > 0) or (abs(slip_bps_add) > 0)

    if execution_mode == "dynamic":
        engine = BacktestEngine(
            strat,
            initial_cash=10000.0,
            dynamic_execution=True,
            base_maker_fill_ratio=0.8,
            vol_ema_alpha=0.05,
            vol_to_maker_k=50.0,
            maker_slippage_bps=0.5,
            taker_slippage_bps=2.0,
            maker_slippage_vol_mult=0.1,
            taker_slippage_vol_mult=0.3,
            maker_slippage_bps_cap=1.0,
            taker_slippage_bps_cap=3.0,
            execution_seed="universe_dyn_v1",
        )
    else:
        engine = BacktestEngine(
            strat,
            initial_cash=10000.0,
            maker_fill_ratio=0.6,
            maker_slippage_bps=0.5,
            taker_slippage_bps=2.0,
            execution_seed="universe_static_v1",
        )

    engine.run(data)
    rep = engine.accountant.generate_report()
    rep_cost = None
    if stress_on:
        strat_cost = TrendShortStrategy(cfg)
        if execution_mode == "dynamic":
            engine_cost = BacktestEngine(
                strat_cost,
                initial_cash=10000.0,
                dynamic_execution=True,
                base_maker_fill_ratio=0.8,
                vol_ema_alpha=0.05,
                vol_to_maker_k=50.0,
                maker_slippage_bps=0.5,
                taker_slippage_bps=2.0,
                maker_slippage_vol_mult=0.1,
                taker_slippage_vol_mult=0.3,
                maker_slippage_bps_cap=1.0,
                taker_slippage_bps_cap=3.0,
                fee_bps_add=fee_bps_add,
                slippage_bps_add=slip_bps_add,
                execution_seed="universe_dyn_v1",
            )
        else:
            engine_cost = BacktestEngine(
                strat_cost,
                initial_cash=10000.0,
                maker_fill_ratio=0.6,
                maker_slippage_bps=0.5,
                taker_slippage_bps=2.0,
                fee_bps_add=fee_bps_add,
                slippage_bps_add=slip_bps_add,
                execution_seed="universe_static_v1",
            )
        engine_cost.run(data)
        rep_cost = engine_cost.accountant.generate_report()
    rep["Symbol"] = symbol
    rep["Days"] = days
    rep["Execution Mode"] = execution_mode
    rep["ReturnPct"] = pd.to_numeric(rep["Net ReturnPct"], errors="coerce").fillna(0.0)
    rep["PnL_to_DD"] = pd.to_numeric(rep["PnL_to_DD"], errors="coerce").fillna(0.0)
    rep["CostStressFeeBps"] = float(fee_bps_add)
    rep["CostStressSlippageBps"] = float(slip_bps_add)
    if rep_cost is not None and not rep_cost.empty:
        rep["CostAdjNetPnL"] = pd.to_numeric(rep_cost["Net PnL (Total)"], errors="coerce").fillna(0.0)
        rep["CostAdjReturnPct"] = pd.to_numeric(rep_cost["Net ReturnPct"], errors="coerce").fillna(0.0)
        rep["CostAdjPnL_to_DD"] = pd.to_numeric(rep_cost["PnL_to_DD"], errors="coerce").fillna(0.0)
    else:
        rep["CostAdjNetPnL"] = pd.to_numeric(rep["Net PnL (Total)"], errors="coerce").fillna(0.0)
        rep["CostAdjReturnPct"] = pd.to_numeric(rep["Net ReturnPct"], errors="coerce").fillna(0.0)
        rep["CostAdjPnL_to_DD"] = pd.to_numeric(rep["PnL_to_DD"], errors="coerce").fillna(0.0)
    return rep


def main():
    output_dir = os.environ.get("OUTPUT_DIR", "reports")
    os.makedirs(output_dir, exist_ok=True)
    topn = int(os.environ.get("TOPN", "20"))
    um_rows = get_um_perp_universe_top_by_quote_volume(limit=topn)
    symbols = [_to_slash_symbol(s) for s, _ in um_rows]
    qv_map = {_to_slash_symbol(s): float(qv) for s, qv in um_rows}

    days = int(os.environ.get("DAYS", "180"))
    mode = os.environ.get("EXECUTION_MODE", "dynamic").lower()
    if mode not in {"dynamic", "static"}:
        mode = "dynamic"

    min_trades = int(os.environ.get("MIN_TRADES", "50"))
    max_dd_abs = float(os.environ.get("MAX_DD_ABS", "0.30"))
    min_return = float(os.environ.get("MIN_RETURN", "0.02"))
    min_pnl_to_dd = float(os.environ.get("MIN_PNL_TO_DD", "0.2"))
    min_cost_adj_return = float(os.environ.get("MIN_COST_ADJ_RETURN", "-1e18") or -1e18)

    rows = []
    started = time.time()
    _maybe_generate_pump_fade_signal_csv(symbols, output_dir)
    _maybe_generate_pump_fade_edge_csv(symbols, output_dir)
    for sym in symbols:
        rep = run_symbol(sym, days=days, execution_mode=mode)
        if rep is None or rep.empty:
            continue
        rows.append(rep)
    if not rows:
        raise ValueError("No symbols produced reports")
    df = pd.concat(rows, ignore_index=True)
    df["QuoteVolume24h"] = df["Symbol"].map(qv_map).fillna(0.0).astype(float)

    cols = [
        "Symbol",
        "Days",
        "Execution Mode",
        "QuoteVolume24h",
        "Net PnL (Total)",
        "ReturnPct",
        "Max Drawdown",
        "PnL_to_DD",
        "CostAdjNetPnL",
        "CostAdjReturnPct",
        "CostAdjPnL_to_DD",
        "CostStressFeeBps",
        "CostStressSlippageBps",
        "Total Funding",
        "Total Fees",
        "Maker Ratio",
        "Avg Slippage (bps)",
        "Trade Count",
    ]
    df = df[cols]
    sig = _load_pump_fade_signal_df()
    if sig is not None and not sig.empty:
        df = df.merge(sig, on="Symbol", how="left")
        df["PumpFadeEvents"] = pd.to_numeric(df.get("PumpFadeEvents", 0), errors="coerce").fillna(0).astype(int)
    edge = _load_pump_fade_edge_df()
    if edge is not None and not edge.empty:
        df = df.merge(edge, on="Symbol", how="left")
    sort_key = "CostAdjNetPnL" if (abs(float(os.environ.get("COST_STRESS_FEE_BPS", "0") or 0.0)) > 0 or abs(float(os.environ.get("COST_STRESS_SLIPPAGE_BPS", "0") or 0.0)) > 0) else "Net PnL (Total)"
    df_rank = df.sort_values([sort_key], ascending=False)


    if str(os.environ.get("TREND_SHORT_UNIVERSE_FILTER", "") or "").strip():
        df_rank = _apply_trendshort_filter(df_rank).reset_index(drop=True)

    out_rank = f"{output_dir}/universe_rank_{mode}_{days}d.csv"
    df_rank.to_csv(out_rank, index=False)

    df_wl = df_rank.copy()
    df_wl["Pass"] = (
        (df_wl["Trade Count"] >= min_trades)
        & (df_wl["Max Drawdown"].abs() <= max_dd_abs)
        & (df_wl["ReturnPct"] >= min_return)
        & (df_wl["PnL_to_DD"].fillna(0.0) >= min_pnl_to_dd)
        & (df_wl["CostAdjReturnPct"].fillna(0.0) >= min_cost_adj_return)
    )
    if sig is not None and str(os.environ.get("PUMP_FADE_REQUIRE", "") or "").strip().upper() in {"1", "TRUE", "YES", "Y"}:
        min_ev = int(float(os.environ.get("PUMP_FADE_MIN_EVENTS", "1") or 1))
        min_mean = float(os.environ.get("PUMP_FADE_MIN_MEAN_RETURN", "0") or 0.0)
        df_wl["Pass"] = df_wl["Pass"] & (df_wl.get("PumpFadeEvents", 0).fillna(0).astype(int) >= min_ev) & (df_wl.get("PumpFadeShortMean", 0.0).fillna(0.0) >= min_mean)
    if edge is not None and str(os.environ.get("PUMP_FADE_EDGE_REQUIRE", "") or "").strip().upper() in {"1", "TRUE", "YES", "Y"}:
        min_edge = float(os.environ.get("PUMP_FADE_MIN_EDGE_SCORE", "30") or 30.0)
        df_wl["Pass"] = df_wl["Pass"] & (df_wl.get("PumpFadeEdgeScore", 0.0).fillna(0.0) >= min_edge)
    df_wl = df_wl[df_wl["Pass"]].drop(columns=["Pass"])
    out_wl = f"{output_dir}/universe_whitelist_{mode}_{days}d.csv"
    df_wl.to_csv(out_wl, index=False)

    print(df_rank.head(20).to_string(index=False))
    print(f"Saved to {out_rank}")
    print(f"Saved to {out_wl} (filters: MIN_TRADES={min_trades}, MAX_DD_ABS={max_dd_abs}, MIN_RETURN={min_return}, MIN_PNL_TO_DD={min_pnl_to_dd})")
    print(f"Elapsed {time.time()-started:.1f}s for {len(symbols)} symbols")
    return out_rank, out_wl


if __name__ == "__main__":
    main()
