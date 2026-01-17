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
import time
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
        allowed.add(s.get("symbol"))

    tickers = client.ticker_24hr_price_change()
    rows = []
    for t in tickers:
        sym = t.get("symbol")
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
    sort_key = "CostAdjNetPnL" if (abs(float(os.environ.get("COST_STRESS_FEE_BPS", "0") or 0.0)) > 0 or abs(float(os.environ.get("COST_STRESS_SLIPPAGE_BPS", "0") or 0.0)) > 0) else "Net PnL (Total)"
    df_rank = df.sort_values([sort_key], ascending=False)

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
