from __future__ import annotations

import argparse
import csv
import json
import time
from dataclasses import asdict
from itertools import product
from pathlib import Path

from src.core.backtest_engine import BacktestEngine
from src.core.data_feed import BinanceDataFeed
from src.strategies.trend_short_enhanced import TrendShortEnhancedConfig, TrendShortEnhancedStrategy


def _utc_ms() -> int:
    return int(time.time() * 1000)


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


def _write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fieldnames)
        wr.writeheader()
        for r in rows:
            wr.writerow({k: r.get(k, "") for k in fieldnames})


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


def _parse_float_list(s: str) -> list[float]:
    out: list[float] = []
    for part in str(s or "").split(","):
        part = part.strip()
        if not part:
            continue
        out.append(float(part))
    if not out:
        raise SystemExit("empty float list")
    return out


def _run_combo(
    symbol_data: dict[str, list],
    base_cfg: TrendShortEnhancedConfig,
    dynamic_execution: bool,
    fee_bps_add: float,
    slippage_bps_add: float,
    high_thr: float,
    low_thr: float,
    mult: float,
    out_dir: Path,
    write_symbol_csv: bool,
) -> dict:
    summaries: list[dict] = []
    returns: list[float] = []
    for sym, data in symbol_data.items():
        cfg = TrendShortEnhancedConfig(
            **{
                **asdict(base_cfg),
                "symbol": sym,
                "enable_volatility_adaptive": True,
                "high_volatility_threshold": float(high_thr),
                "low_volatility_threshold": float(low_thr),
                "volatility_hold_multiplier": float(mult),
            }
        )
        strat = TrendShortEnhancedStrategy(cfg)
        seed = f"sweep_{sym}_{high_thr}_{low_thr}_{mult}_{int(base_cfg.min_hold_hours)}_{int(base_cfg.fast_window)}_{int(base_cfg.slow_window)}"
        engine = (
            BacktestEngine(
                strat,
                initial_cash=float(base_cfg.max_capital),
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
                fee_bps_add=float(fee_bps_add),
                slippage_bps_add=float(slippage_bps_add),
                execution_seed=seed,
                rebalance_deadband_bps=30.0,
                min_notional_diff=5.0,
            )
            if dynamic_execution
            else BacktestEngine(
                strat,
                initial_cash=float(base_cfg.max_capital),
                dynamic_execution=False,
                maker_fill_ratio=0.6,
                maker_slippage_bps=0.5,
                taker_slippage_bps=2.0,
                fee_bps_add=float(fee_bps_add),
                slippage_bps_add=float(slippage_bps_add),
                execution_seed=seed,
                rebalance_deadband_bps=30.0,
                min_notional_diff=5.0,
            )
        )
        engine.run(data)
        rep = engine.accountant.generate_report()
        if rep is None or rep.empty:
            continue
        summary = rep.to_dict(orient="records")[0]
        summary.update(
            {
                "symbol": sym,
                "high_volatility_threshold": float(high_thr),
                "low_volatility_threshold": float(low_thr),
                "volatility_hold_multiplier": float(mult),
            }
        )
        summaries.append(summary)
        try:
            returns.append(float(summary.get("Net ReturnPct", 0.0) or 0.0))
        except Exception:
            returns.append(0.0)
        if write_symbol_csv:
            prefix = out_dir / f"{sym.replace('/', '_')}_{int(_utc_ms())}"
            engine.accountant.to_csv(str(prefix))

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
            "base": asdict(base_cfg),
            "high_volatility_threshold": float(high_thr),
            "low_volatility_threshold": float(low_thr),
            "volatility_hold_multiplier": float(mult),
            "fee_bps_add": float(fee_bps_add),
            "slippage_bps_add": float(slippage_bps_add),
            "dynamic_execution": bool(dynamic_execution),
        },
        "summaries": summaries,
    }
    out_bundle = out_dir / f"bundle_{_utc_ms()}.json"
    out_bundle.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return bundle


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols-csv", required=True)
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--execution-mode", default="dynamic", choices=["dynamic", "static"])
    ap.add_argument("--output-dir", default="temp_debug/trendshort_enhanced_sweep")
    ap.add_argument("--write-symbol-csv", action="store_true")
    ap.add_argument("--fee-bps-add", type=float, default=0.0)
    ap.add_argument("--slippage-bps-add", type=float, default=0.0)
    ap.add_argument("--fast-window", type=int, default=24)
    ap.add_argument("--slow-window", type=int, default=72)
    ap.add_argument("--min-hold-hours", type=int, default=72)
    ap.add_argument("--max-capital", type=float, default=10000.0)
    ap.add_argument("--leverage", type=float, default=1.0)
    ap.add_argument("--hysteresis-bps", type=float, default=0.0)
    ap.add_argument("--adx-window", type=int, default=14)
    ap.add_argument("--min-adx", type=float, default=0.0)
    ap.add_argument("--max-funding-pay-rate", type=float, default=0.00005)
    ap.add_argument("--trade-only-on-funding-time", action="store_true")
    ap.add_argument("--rsi-window", type=int, default=14)
    ap.add_argument("--rsi-oversold", type=float, default=30.0)
    ap.add_argument("--macd-fast", type=int, default=12)
    ap.add_argument("--macd-slow", type=int, default=26)
    ap.add_argument("--macd-signal", type=int, default=9)
    ap.add_argument("--sideways-threshold", type=float, default=0.005)
    ap.add_argument("--enable-signal-scoring", action="store_true")
    ap.add_argument("--signal-score-thresholds", default="")
    ap.add_argument("--signal-score-threshold", type=float, default=0.0)
    ap.add_argument("--rsi-score-weight", type=float, default=0.3)
    ap.add_argument("--macd-score-weight", type=float, default=0.3)
    ap.add_argument("--market-state-score-weight", type=float, default=0.2)
    ap.add_argument("--volatility-score-weight", type=float, default=0.2)
    ap.add_argument("--high-thresholds", required=True)
    ap.add_argument("--low-thresholds", required=True)
    ap.add_argument("--hold-multipliers", required=True)
    args = ap.parse_args()

    symbols = _load_symbols_csv(Path(args.symbols_csv).resolve())
    if not symbols:
        raise SystemExit("No symbols")

    feed = BinanceDataFeed()
    symbol_data: dict[str, list] = {}
    for sym in symbols:
        data = feed.fetch_history_sdk(sym, days=int(args.days), interval=str(args.interval))
        if data:
            symbol_data[sym] = data
    if not symbol_data:
        raise SystemExit("No market data")

    base_cfg_template = TrendShortEnhancedConfig(
        symbol="",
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
        enable_rsi_confirm=True,
        rsi_window=int(args.rsi_window),
        rsi_oversold=float(args.rsi_oversold),
        enable_macd_confirm=True,
        macd_fast=int(args.macd_fast),
        macd_slow=int(args.macd_slow),
        macd_signal=int(args.macd_signal),
        enable_market_state_filter=True,
        sideways_threshold=float(args.sideways_threshold),
        enable_volatility_adaptive=True,
        enable_signal_scoring=bool(args.enable_signal_scoring),
        signal_score_threshold=float(args.signal_score_threshold or 0.0),
        rsi_score_weight=float(args.rsi_score_weight),
        macd_score_weight=float(args.macd_score_weight),
        market_state_score_weight=float(args.market_state_score_weight),
        volatility_score_weight=float(args.volatility_score_weight),
    )

    high_list = _parse_float_list(args.high_thresholds)
    low_list = _parse_float_list(args.low_thresholds)
    mult_list = _parse_float_list(args.hold_multipliers)
    score_thr_list: list[float] = []
    if bool(args.enable_signal_scoring):
        if str(args.signal_score_thresholds or "").strip():
            score_thr_list = _parse_float_list(args.signal_score_thresholds)
        else:
            score_thr_list = [float(args.signal_score_threshold or 0.0)]
            if score_thr_list == [0.0]:
                score_thr_list = [0.5]
    else:
        score_thr_list = [0.0]

    out_root = Path(str(args.output_dir or "").strip()).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    dynamic_execution = str(args.execution_mode) == "dynamic"
    combos = list(product(score_thr_list, high_list, low_list, mult_list))
    for i, (score_thr, high_thr, low_thr, mult) in enumerate(combos, start=1):
        base_cfg = (
            TrendShortEnhancedConfig(**{**asdict(base_cfg_template), "signal_score_threshold": float(score_thr)})
            if bool(args.enable_signal_scoring)
            else base_cfg_template
        )
        run_dir = (
            out_root / f"run_{i:03d}_score{score_thr}_high{high_thr}_low{low_thr}_m{mult}"
            if bool(args.enable_signal_scoring)
            else out_root / f"run_{i:03d}_high{high_thr}_low{low_thr}_m{mult}"
        )
        run_dir.mkdir(parents=True, exist_ok=True)
        bundle = _run_combo(
            symbol_data=symbol_data,
            base_cfg=base_cfg,
            dynamic_execution=dynamic_execution,
            fee_bps_add=float(args.fee_bps_add),
            slippage_bps_add=float(args.slippage_bps_add),
            high_thr=float(high_thr),
            low_thr=float(low_thr),
            mult=float(mult),
            out_dir=run_dir,
            write_symbol_csv=bool(args.write_symbol_csv),
        )
        agg = bundle.get("aggregate", {}) if isinstance(bundle.get("aggregate", {}), dict) else {}
        rows.append(
            {
                "run": int(i),
                "signal_score_threshold": float(score_thr),
                "high_volatility_threshold": float(high_thr),
                "low_volatility_threshold": float(low_thr),
                "volatility_hold_multiplier": float(mult),
                "symbols": int(agg.get("symbols", 0) or 0),
                "mean_return_pct": float(agg.get("mean_return_pct", 0.0) or 0.0),
                "p10_return_pct": float(agg.get("p10_return_pct", 0.0) or 0.0),
                "p50_return_pct": float(agg.get("p50_return_pct", 0.0) or 0.0),
                "p90_return_pct": float(agg.get("p90_return_pct", 0.0) or 0.0),
                "min_return_pct": float(agg.get("min_return_pct", 0.0) or 0.0),
                "max_return_pct": float(agg.get("max_return_pct", 0.0) or 0.0),
                "run_dir": str(run_dir).replace("\\", "/"),
            }
        )

    rows_sorted = sorted(rows, key=lambda r: float(r.get("mean_return_pct", 0.0)), reverse=True)
    fieldnames = [
        "run",
        "symbols",
        "signal_score_threshold",
        "high_volatility_threshold",
        "low_volatility_threshold",
        "volatility_hold_multiplier",
        "mean_return_pct",
        "p10_return_pct",
        "p50_return_pct",
        "p90_return_pct",
        "min_return_pct",
        "max_return_pct",
        "run_dir",
    ]
    _write_csv(out_root / "sweep_summary.csv", rows_sorted, fieldnames)
    (out_root / "sweep_summary.json").write_text(json.dumps({"rows": rows_sorted}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"out_dir": str(out_root).replace("\\", "/"), "runs": len(rows_sorted), "top": rows_sorted[:5]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
