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
from src.strategies.trend_directional_perp import TrendDirectionalPerpConfig, TrendDirectionalPerpStrategy


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _json_sanitize(x):
    if x is None:
        return None
    if isinstance(x, (str, int, float, bool)):
        return x
    if isinstance(x, complex):
        if abs(x.imag) < 1e-12:
            return float(x.real)
        return str(x)
    if isinstance(x, dict):
        return {str(k): _json_sanitize(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json_sanitize(v) for v in x]
    try:
        item = getattr(x, "item", None)
        if callable(item):
            return _json_sanitize(item())
    except Exception:
        pass
    try:
        return float(x)
    except Exception:
        return str(x)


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


def _mode_to_flags(mode: str) -> tuple[bool, bool]:
    m = str(mode or "").strip().lower()
    if m == "short_only":
        return (False, True)
    if m == "long_only":
        return (True, False)
    return (True, True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    ap.add_argument("--symbols-csv", default="", help="CSV with Symbol column (e.g. universe_whitelist_*.csv)")
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--end-offset-days", type=int, default=0)
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--mode", default="short_only", choices=["short_only", "long_only", "long_short"])
    ap.add_argument("--execution-mode", default="dynamic", choices=["dynamic", "static"])
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--fee-bps-add", type=float, default=0.0)
    ap.add_argument("--slippage-bps-add", type=float, default=0.0)
    ap.add_argument("--maker-slippage-bps", type=float, default=None)
    ap.add_argument("--taker-slippage-bps", type=float, default=None)
    ap.add_argument("--maker-fill-ratio", type=float, default=None)
    ap.add_argument("--base-maker-fill-ratio", type=float, default=None)
    ap.add_argument("--rebalance-deadband-bps", type=float, default=None)
    ap.add_argument("--min-notional-diff", type=float, default=None)
    ap.add_argument("--fast-window", type=int, default=24)
    ap.add_argument("--slow-window", type=int, default=72)
    ap.add_argument("--max-capital", type=float, default=10000.0)
    ap.add_argument("--leverage", type=float, default=1.0)
    ap.add_argument("--min-hold-hours", type=int, default=720)
    ap.add_argument("--ema-spread-min-bps", type=float, default=0.0)
    ap.add_argument("--signal-confirm-bars", type=int, default=1)
    ap.add_argument("--chop-window-bars", type=int, default=48)
    ap.add_argument("--chop-ratio-max", type=float, default=1.0)
    ap.add_argument("--vol-window-bars", type=int, default=48)
    ap.add_argument("--vol-min-bps", type=float, default=0.0)
    ap.add_argument("--trend-z-window-bars", type=int, default=48)
    ap.add_argument("--trend-z-min", type=float, default=0.0)
    ap.add_argument("--trend-filter-enabled", action="store_true")
    ap.add_argument("--trend-strength-min-bps", type=float, default=0.0)
    ap.add_argument("--trend-price-below-slow-min-bps", type=float, default=0.0)
    ap.add_argument("--trend-ma-fast", type=int, default=168)
    ap.add_argument("--trend-ma-mid", type=int, default=600)
    ap.add_argument("--trend-ma-slow", type=int, default=2376)
    ap.add_argument("--trend-confirm-bars", type=int, default=1)
    ap.add_argument("--stop-bps-sim", type=float, default=0.0)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir)
    out_dir = out_root / "backtests" / f"trend_directional_perp_{int(args.days)}d_{args.execution_mode}"
    out_dir.mkdir(parents=True, exist_ok=True)

    symbols_csv = str(args.symbols_csv or "").strip()
    if symbols_csv:
        symbols = _load_symbols_csv(Path(symbols_csv).resolve())
    else:
        symbols = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    if not symbols:
        raise SystemExit("No symbols")

    allow_long, allow_short = _mode_to_flags(str(args.mode))

    feed = BinanceDataFeed()
    summaries: list[dict] = []
    for sym in symbols:
        base_days = int(args.days)
        end_offset_days = max(0, int(args.end_offset_days or 0))
        fetch_days = int(base_days + end_offset_days)
        data = feed.fetch_history_sdk(sym, days=fetch_days, interval=str(args.interval))
        if not data:
            continue
        try:
            end_ts = max(int(md.timestamp) for md in data) - int(end_offset_days) * 24 * 3600 * 1000
            start_ts = int(end_ts - int(base_days) * 24 * 3600 * 1000)
            data = [md for md in data if int(md.timestamp) >= start_ts and int(md.timestamp) <= int(end_ts)]
        except Exception:
            pass
        if not data:
            continue

        cfg = TrendDirectionalPerpConfig(
            symbol=sym,
            fast_window=int(args.fast_window),
            slow_window=int(args.slow_window),
            max_capital=float(args.max_capital),
            leverage=float(args.leverage),
            min_hold_hours=int(args.min_hold_hours),
            allow_long=bool(allow_long),
            allow_short=bool(allow_short),
            ema_spread_min_bps=float(args.ema_spread_min_bps or 0.0),
            signal_confirm_bars=int(args.signal_confirm_bars),
            chop_window_bars=int(args.chop_window_bars),
            chop_ratio_max=float(args.chop_ratio_max or 1.0),
            vol_window_bars=int(args.vol_window_bars),
            vol_min_bps=float(args.vol_min_bps or 0.0),
            trend_z_window_bars=int(args.trend_z_window_bars),
            trend_z_min=float(args.trend_z_min or 0.0),
            trend_filter_enabled=bool(args.trend_filter_enabled),
            trend_strength_min_bps=float(args.trend_strength_min_bps or 0.0),
            trend_price_below_slow_min_bps=float(args.trend_price_below_slow_min_bps or 0.0),
            trend_ma_fast=int(args.trend_ma_fast),
            trend_ma_mid=int(args.trend_ma_mid),
            trend_ma_slow=int(args.trend_ma_slow),
            trend_confirm_bars=int(args.trend_confirm_bars),
        )
        strat = TrendDirectionalPerpStrategy(cfg)
        maker_slip = float(args.maker_slippage_bps) if args.maker_slippage_bps is not None else 0.5
        taker_slip = float(args.taker_slippage_bps) if args.taker_slippage_bps is not None else 2.0
        maker_fill = float(args.maker_fill_ratio) if args.maker_fill_ratio is not None else 0.6
        base_maker_fill = float(args.base_maker_fill_ratio) if args.base_maker_fill_ratio is not None else 0.8
        deadband_bps = float(args.rebalance_deadband_bps) if args.rebalance_deadband_bps is not None else 30.0
        min_notional = float(args.min_notional_diff) if args.min_notional_diff is not None else 5.0
        fee_bps_add = float(args.fee_bps_add or 0.0)
        slippage_bps_add = float(args.slippage_bps_add or 0.0)
        seed_suffix = f"endoff{end_offset_days}d" if end_offset_days > 0 else "endoff0d"

        engine = (
            BacktestEngine(
                strat,
                initial_cash=float(args.max_capital),
                dynamic_execution=True,
                base_maker_fill_ratio=base_maker_fill,
                vol_ema_alpha=0.05,
                vol_to_maker_k=50.0,
                maker_slippage_bps=maker_slip,
                taker_slippage_bps=taker_slip,
                maker_slippage_vol_mult=0.1,
                taker_slippage_vol_mult=0.3,
                maker_slippage_bps_cap=1.0,
                taker_slippage_bps_cap=3.0,
                fee_bps_add=fee_bps_add,
                slippage_bps_add=slippage_bps_add,
                execution_seed=f"trenddirperp_{sym}_{args.days}d_dyn_{args.mode}_{seed_suffix}",
                rebalance_deadband_bps=deadband_bps,
                min_notional_diff=min_notional,
                stop_bps_sim=float(args.stop_bps_sim or 0.0),
            )
            if str(args.execution_mode) == "dynamic"
            else BacktestEngine(
                strat,
                initial_cash=float(args.max_capital),
                dynamic_execution=False,
                maker_fill_ratio=maker_fill,
                maker_slippage_bps=maker_slip,
                taker_slippage_bps=taker_slip,
                fee_bps_add=fee_bps_add,
                slippage_bps_add=slippage_bps_add,
                execution_seed=f"trenddirperp_{sym}_{args.days}d_static_{args.mode}_{seed_suffix}",
                rebalance_deadband_bps=deadband_bps,
                min_notional_diff=min_notional,
                stop_bps_sim=float(args.stop_bps_sim or 0.0),
            )
        )
        engine.run(data)
        rep = engine.accountant.generate_report()
        prefix = out_dir / f"{sym.replace('/', '_')}_{int(_utc_ms())}"
        engine.accountant.to_csv(str(prefix))

        summary = rep.to_dict(orient="records")[0] if (rep is not None and not rep.empty) else {}
        summary = _json_sanitize(summary) if isinstance(summary, dict) else {}
        summary.update(
            {
                "ts_ms": _utc_ms(),
                "symbol": sym,
                "days": int(args.days),
                "end_offset_days": int(end_offset_days),
                "interval": str(args.interval),
                "mode": str(args.mode),
                "execution_mode": str(args.execution_mode),
                "fast_window": int(args.fast_window),
                "slow_window": int(args.slow_window),
                "max_capital": float(args.max_capital),
                "leverage": float(args.leverage),
                "min_hold_hours": int(args.min_hold_hours),
                "allow_long": bool(allow_long),
                "allow_short": bool(allow_short),
                "stop_bps_sim": float(args.stop_bps_sim or 0.0),
                "csv_prefix": str(prefix).replace("\\", "/"),
            }
        )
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

    bundle = {"ts_ms": _utc_ms(), "aggregate": agg, "summaries": summaries}
    out_bundle = out_dir / f"bundle_{_utc_ms()}.json"
    bundle = _json_sanitize(bundle) if isinstance(bundle, dict) else bundle
    _write_json(out_bundle, bundle if isinstance(bundle, dict) else {"bundle": bundle})
    print(json.dumps(bundle, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
