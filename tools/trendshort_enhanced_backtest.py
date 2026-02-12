from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.core.backtest_engine import BacktestEngine
from src.core.data_feed import BinanceDataFeed
from src.strategies.trend_short_enhanced import TrendShortEnhancedConfig, TrendShortEnhancedStrategy


from typing import Any


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _write_json(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _load_symbols_csv(path: Path) -> list[str]:
    if not path.exists():
        raise SystemExit(f"symbols csv not found: {path.as_posix()}")
    with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        rd = csv.DictReader(f)
        headers = [str(h or "").strip() for h in (rd.fieldnames or [])]
        sym_col = ""
        for k in headers:
            if k.lower() == "symbol":
                sym_col = k
                break
        if not sym_col:
            sym_col = headers[0] if headers else "Symbol"
        out: list[str] = []
        for r in rd:
            s = str((r or {}).get(sym_col, "") or "").strip()
            if s:
                out.append(s)
        return sorted(set(out))


def _percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    xs = sorted(vals)
    if len(xs) == 1:
        return float(xs[0])
    p = min(100.0, max(0.0, float(p)))
    k = (len(xs) - 1) * (p / 100.0)
    f = int(k)
    c = min(len(xs) - 1, f + 1)
    if f == c:
        return float(xs[f])
    d0 = xs[f] * (c - k)
    d1 = xs[c] * (k - f)
    return float(d0 + d1)


def main() -> int:
    ap = argparse.ArgumentParser(description="TrendShort Enhanced Backtest - 多因子确认 + 波动率自适应")
    ap.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    ap.add_argument("--symbols-csv", default="", help="CSV with Symbol column")
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--execution-mode", default="dynamic", choices=["dynamic", "static"])
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--fee-bps-add", type=float, default=0.0)
    ap.add_argument("--slippage-bps-add", type=float, default=0.0)
    ap.add_argument("--fast-window", type=int, default=24)
    ap.add_argument("--slow-window", type=int, default=72)
    ap.add_argument("--min-hold-hours", type=int, default=72)
    ap.add_argument("--max-capital", type=float, default=10000.0)
    ap.add_argument("--leverage", type=float, default=1.0)
    ap.add_argument("--hysteresis-bps", type=float, default=0.0)
    ap.add_argument("--flip-trend-signal", action="store_true")
    ap.add_argument("--adx-window", type=int, default=14)
    ap.add_argument("--min-adx", type=float, default=0.0)
    ap.add_argument("--max-funding-pay-rate", type=float, default=0.00005)
    ap.add_argument("--trade-only-on-funding-time", action="store_true")
    ap.add_argument("--enable-rsi-confirm", action="store_true", help="启用 RSI 多因子确认")
    ap.add_argument("--rsi-window", type=int, default=14)
    ap.add_argument("--rsi-oversold", type=float, default=30.0)
    ap.add_argument("--rsi-overbought", type=float, default=70.0)
    ap.add_argument("--enable-macd-confirm", action="store_true", help="启用 MACD 多因子确认")
    ap.add_argument("--macd-fast", type=int, default=12)
    ap.add_argument("--macd-slow", type=int, default=26)
    ap.add_argument("--macd-signal", type=int, default=9)
    ap.add_argument("--enable-volatility-adaptive", action="store_true", help="启用波动率自适应")
    ap.add_argument("--volatility-window", type=int, default=20)
    ap.add_argument("--high-volatility-threshold", type=float, default=0.03)
    ap.add_argument("--low-volatility-threshold", type=float, default=0.01)
    ap.add_argument("--volatility-hold-multiplier", type=float, default=1.5)
    ap.add_argument("--enable-market-state-filter", action="store_true", help="启用市场状态过滤（震荡市不开仓）")
    ap.add_argument("--sideways-threshold", type=float, default=0.005)
    ap.add_argument("--enable-signal-scoring", action="store_true", help="P0: 启用信号组合评分模式（替代独立否决）")
    ap.add_argument("--signal-score-threshold", type=float, default=0.5, help="P0: 信号评分门槛")
    ap.add_argument("--rsi-score-weight", type=float, default=0.3)
    ap.add_argument("--macd-score-weight", type=float, default=0.3)
    ap.add_argument("--market-state-score-weight", type=float, default=0.2)
    ap.add_argument("--volatility-score-weight", type=float, default=0.2)
    ap.add_argument("--enable-regime-adaptive", action="store_true", help="P1: 启用市场状态自适应参数调整")
    ap.add_argument("--high-vol-min-hold-mult", type=float, default=2.0)
    ap.add_argument("--ranging-disable-entry", action="store_true")
    ap.add_argument("--no-ranging-disable-entry", action="store_true")
    ap.add_argument("--ranging-position-mult", type=float, default=0.5)
    ap.add_argument("--allow-sideways-entry", action="store_true")
    ap.add_argument("--no-allow-sideways-entry", action="store_true")
    ap.add_argument("--reduce-in-sideways", action="store_true")
    ap.add_argument("--no-reduce-in-sideways", action="store_true")
    ap.add_argument("--reduce-once-on-trending-to-sideways", action="store_true")
    ap.add_argument("--no-reduce-once-on-trending-to-sideways", action="store_true")
    ap.add_argument("--min-trending-hours-to-reset-reduce", type=int, default=4)
    ap.add_argument("--reduce-sideways-cooldown-hours", type=int, default=0)
    ap.add_argument("--trending-hold-mult", type=float, default=0.8)
    ap.add_argument("--enable-momentum-reversal", action="store_true", help="P2: 启用动量衰减检测")
    ap.add_argument("--momentum-lookback", type=int, default=20)
    ap.add_argument("--reversal-lookback", type=int, default=5)
    ap.add_argument("--momentum-threshold", type=float, default=0.01)
    ap.add_argument("--reversal-threshold", type=float, default=0.005)
    ap.add_argument("--enable-crash-protection", action="store_true", help="P3: 启用极端波动保护")
    ap.add_argument("--crash-threshold-24h", type=float, default=-0.15)
    ap.add_argument("--crash-cooldown-hours", type=int, default=24)
    ap.add_argument("--crash-reduce-position", action="store_true")
    ap.add_argument("--crash-position-mult", type=float, default=0.5)
    ap.add_argument("--crash-use-atr-trigger", action="store_true")
    ap.add_argument("--crash-atr-mult", type=float, default=2.0)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir)
    out_dir = out_root / "backtests" / f"trendshort_enhanced_{int(args.days)}d_{args.execution_mode}"
    out_dir.mkdir(parents=True, exist_ok=True)

    symbols_csv = str(args.symbols_csv or "").strip()
    if symbols_csv:
        symbols = _load_symbols_csv(Path(symbols_csv).resolve())
    else:
        symbols = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    if not symbols:
        raise SystemExit("No symbols")

    feed = BinanceDataFeed()
    summaries: list[dict[str, Any]] = []

    for sym in symbols:
        data = feed.fetch_history_sdk(sym, days=int(args.days), interval=str(args.interval))
        if not data:
            continue

        ranging_disable_entry = None
        if bool(args.ranging_disable_entry) and bool(args.no_ranging_disable_entry):
            raise SystemExit("invalid args: set only one of --ranging-disable-entry / --no-ranging-disable-entry")
        if bool(args.ranging_disable_entry):
            ranging_disable_entry = True
        if bool(args.no_ranging_disable_entry):
            ranging_disable_entry = False

        allow_sideways_entry = None
        if bool(args.allow_sideways_entry) and bool(args.no_allow_sideways_entry):
            raise SystemExit("invalid args: set only one of --allow-sideways-entry / --no-allow-sideways-entry")
        if bool(args.allow_sideways_entry):
            allow_sideways_entry = True
        if bool(args.no_allow_sideways_entry):
            allow_sideways_entry = False

        reduce_in_sideways = None
        if bool(args.reduce_in_sideways) and bool(args.no_reduce_in_sideways):
            raise SystemExit("invalid args: set only one of --reduce-in-sideways / --no-reduce-in-sideways")
        if bool(args.reduce_in_sideways):
            reduce_in_sideways = True
        if bool(args.no_reduce_in_sideways):
            reduce_in_sideways = False

        reduce_once = None
        if bool(args.reduce_once_on_trending_to_sideways) and bool(args.no_reduce_once_on_trending_to_sideways):
            raise SystemExit(
                "invalid args: set only one of --reduce-once-on-trending-to-sideways / --no-reduce-once-on-trending-to-sideways"
            )
        if bool(args.reduce_once_on_trending_to_sideways):
            reduce_once = True
        if bool(args.no_reduce_once_on_trending_to_sideways):
            reduce_once = False

        cfg = TrendShortEnhancedConfig(
            symbol=sym,
            fast_window=int(args.fast_window),
            slow_window=int(args.slow_window),
            adx_window=int(args.adx_window),
            min_adx=float(args.min_adx),
            max_capital=float(args.max_capital),
            leverage=float(args.leverage),
            min_hold_hours=int(args.min_hold_hours),
            max_funding_pay_rate=float(args.max_funding_pay_rate),
            trade_only_on_funding_time=bool(args.trade_only_on_funding_time),
            hysteresis_bps=float(args.hysteresis_bps or 0.0),
            flip_trend_signal=bool(args.flip_trend_signal),
            enable_rsi_confirm=bool(args.enable_rsi_confirm),
            rsi_window=int(args.rsi_window),
            rsi_oversold=float(args.rsi_oversold),
            rsi_overbought=float(args.rsi_overbought),
            enable_macd_confirm=bool(args.enable_macd_confirm),
            macd_fast=int(args.macd_fast),
            macd_slow=int(args.macd_slow),
            macd_signal=int(args.macd_signal),
            enable_volatility_adaptive=bool(args.enable_volatility_adaptive),
            volatility_window=int(args.volatility_window),
            high_volatility_threshold=float(args.high_volatility_threshold),
            low_volatility_threshold=float(args.low_volatility_threshold),
            volatility_hold_multiplier=float(args.volatility_hold_multiplier),
            enable_market_state_filter=bool(args.enable_market_state_filter),
            sideways_threshold=float(args.sideways_threshold),
            # P0: 信号组合评分
            enable_signal_scoring=bool(args.enable_signal_scoring),
            signal_score_threshold=float(args.signal_score_threshold),
            rsi_score_weight=float(args.rsi_score_weight),
            macd_score_weight=float(args.macd_score_weight),
            market_state_score_weight=float(args.market_state_score_weight),
            volatility_score_weight=float(args.volatility_score_weight),
            # P1: 市场状态自适应
            enable_regime_adaptive=bool(args.enable_regime_adaptive),
            high_vol_min_hold_mult=float(args.high_vol_min_hold_mult),
            ranging_disable_entry=bool(ranging_disable_entry) if ranging_disable_entry is not None else False,
            ranging_position_mult=float(args.ranging_position_mult),
            trending_hold_mult=float(args.trending_hold_mult),
            allow_sideways_entry=bool(allow_sideways_entry) if allow_sideways_entry is not None else False,
            reduce_in_sideways=bool(reduce_in_sideways) if reduce_in_sideways is not None else False,
            reduce_once_on_trending_to_sideways=bool(reduce_once) if reduce_once is not None else False,
            min_trending_hours_to_reset_reduce=int(args.min_trending_hours_to_reset_reduce),
            reduce_sideways_cooldown_hours=int(args.reduce_sideways_cooldown_hours),
            # P2: 动量衰减检测
            enable_momentum_reversal=bool(args.enable_momentum_reversal),
            momentum_lookback=int(args.momentum_lookback),
            momentum_threshold=float(args.momentum_threshold),
            reversal_threshold=float(args.reversal_threshold),
            # P3: 极端波动保护
            enable_crash_protection=bool(args.enable_crash_protection),
            crash_threshold_24h=float(args.crash_threshold_24h),
            crash_cooldown_hours=int(args.crash_cooldown_hours),
            crash_reduce_position=bool(args.crash_reduce_position),
            crash_position_mult=float(args.crash_position_mult),
            crash_use_atr_trigger=bool(args.crash_use_atr_trigger),
            crash_atr_mult=float(args.crash_atr_mult),
        )
        strat = TrendShortEnhancedStrategy(cfg)

        fee_bps_add = float(args.fee_bps_add or 0.0)
        slippage_bps_add = float(args.slippage_bps_add or 0.0)

        engine = (
            BacktestEngine(
                strat,
                initial_cash=float(args.max_capital),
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
                slippage_bps_add=slippage_bps_add,
                execution_seed=f"trendshort_enhanced_{sym}_{args.days}d_dyn",
                rebalance_deadband_bps=30.0,
                min_notional_diff=5.0,
            )
            if str(args.execution_mode) == "dynamic"
            else BacktestEngine(
                strat,
                initial_cash=float(args.max_capital),
                dynamic_execution=False,
                maker_fill_ratio=0.6,
                maker_slippage_bps=0.5,
                taker_slippage_bps=2.0,
                fee_bps_add=fee_bps_add,
                slippage_bps_add=slippage_bps_add,
                execution_seed=f"trendshort_enhanced_{sym}_{args.days}d_static",
                rebalance_deadband_bps=30.0,
                min_notional_diff=5.0,
            )
        )
        engine.run(data)
        rep = engine.accountant.generate_report()
        prefix = out_dir / f"{sym.replace('/', '_')}_{int(_utc_ms())}"
        engine.accountant.to_csv(str(prefix))

        summary = rep.to_dict(orient="records")[0] if (rep is not None and not rep.empty) else {}
        summary.update({
            "ts_ms": _utc_ms(),
            "symbol": sym,
            "days": int(args.days),
            "interval": str(args.interval),
            "execution_mode": str(args.execution_mode),
            "min_hold_hours": int(args.min_hold_hours),
            "enable_rsi_confirm": bool(args.enable_rsi_confirm),
            "enable_macd_confirm": bool(args.enable_macd_confirm),
            "enable_volatility_adaptive": bool(args.enable_volatility_adaptive),
            "enable_market_state_filter": bool(args.enable_market_state_filter),
            "enable_signal_scoring": bool(args.enable_signal_scoring),
            "enable_regime_adaptive": bool(args.enable_regime_adaptive),
            "enable_momentum_reversal": bool(args.enable_momentum_reversal),
            "enable_crash_protection": bool(args.enable_crash_protection),
            "csv_prefix": str(prefix).replace("\\", "/"),
        })
        summaries.append(summary)
        _write_json(prefix.with_suffix(".summary.json"), summary)

    if not summaries:
        raise SystemExit("No backtest results")

    returns = []
    for s in summaries:
        try:
            returns.append(float(s.get("Net ReturnPct", 0.0) or 0.0))
        except Exception:
            continue

    agg = {
        "symbols": len(summaries),
        "mean_return_pct": (sum(returns) / len(returns)) if returns else 0.0,
        "p10_return_pct": _percentile(returns, 10.0),
        "p50_return_pct": _percentile(returns, 50.0),
        "p90_return_pct": _percentile(returns, 90.0),
        "min_return_pct": min(returns) if returns else 0.0,
        "max_return_pct": max(returns) if returns else 0.0,
    }

    bundle = {
        "ts_ms": _utc_ms(),
        "aggregate": agg,
        "config": {
            "min_hold_hours": int(args.min_hold_hours),
            "enable_rsi_confirm": bool(args.enable_rsi_confirm),
            "enable_macd_confirm": bool(args.enable_macd_confirm),
            "enable_volatility_adaptive": bool(args.enable_volatility_adaptive),
            "enable_market_state_filter": bool(args.enable_market_state_filter),
            "enable_signal_scoring": bool(args.enable_signal_scoring),
            "signal_score_threshold": float(args.signal_score_threshold),
            "enable_regime_adaptive": bool(args.enable_regime_adaptive),
            "enable_momentum_reversal": bool(args.enable_momentum_reversal),
            "enable_crash_protection": bool(args.enable_crash_protection),
        },
        "summaries": summaries,
    }
    out_bundle = out_dir / f"bundle_{_utc_ms()}.json"
    _write_json(out_bundle, bundle)
    print(json.dumps(bundle, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
