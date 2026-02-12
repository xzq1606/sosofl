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


def _write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    keys: list[str] = []
    for r in rows:
        for k in r.keys():
            if k not in keys:
                keys.append(k)
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=keys)
        wr.writeheader()
        for r in rows:
            wr.writerow(r)


def _short_baseline_return(data) -> float:
    if not data:
        return 0.0
    p0 = float(getattr(data[0], "perp_price", 0.0) or 0.0)
    p1 = float(getattr(data[-1], "perp_price", 0.0) or 0.0)
    if p0 <= 0:
        return 0.0
    spot_ret = (p1 - p0) / p0
    return float(-spot_ret)


def _spot_return(data) -> float:
    if not data:
        return 0.0
    p0 = float(getattr(data[0], "perp_price", 0.0) or 0.0)
    p1 = float(getattr(data[-1], "perp_price", 0.0) or 0.0)
    if p0 <= 0:
        return 0.0
    return float((p1 - p0) / p0)


def _run(sym: str, data, *, args, trend_filter_enabled: bool) -> dict:
    cfg = TrendDirectionalPerpConfig(
        symbol=sym,
        fast_window=int(args.fast_window),
        slow_window=int(args.slow_window),
        max_capital=float(args.max_capital),
        leverage=float(args.leverage),
        min_hold_hours=int(args.min_hold_hours),
        allow_long=False,
        allow_short=True,
        trend_filter_enabled=bool(trend_filter_enabled),
        trend_ma_fast=int(args.trend_ma_fast),
        trend_ma_mid=int(args.trend_ma_mid),
        trend_ma_slow=int(args.trend_ma_slow),
        trend_confirm_bars=int(args.trend_confirm_bars),
    )
    strat = TrendDirectionalPerpStrategy(cfg)
    engine = BacktestEngine(
        strat,
        initial_cash=float(args.max_capital),
        dynamic_execution=(str(args.execution_mode) == "dynamic"),
        execution_seed=f"bear_kpi_{sym}_{trend_filter_enabled}_{args.trend_ma_fast}_{args.trend_confirm_bars}",
    )
    engine.run(data)
    rep = engine.accountant.generate_report()
    row = rep.to_dict(orient="records")[0] if (rep is not None and not rep.empty) else {}
    net = float(row.get("Net ReturnPct", 0.0) or 0.0)
    dd = float(row.get("Max Drawdown", 0.0) or 0.0)
    tc = int(float(row.get("Trade Count", 0.0) or 0.0))
    baseline = _short_baseline_return(data)
    denom = abs(float(baseline))
    beta_capture = (net / denom) if denom > 0 else 0.0
    return {
        "strategy_return": float(net),
        "max_drawdown": float(dd),
        "trade_count": int(tc),
        "short_baseline_return": float(baseline),
        "beta_capture": float(beta_capture),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--execution-mode", default="dynamic", choices=["dynamic", "static"])
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--fast-window", type=int, default=24)
    ap.add_argument("--slow-window", type=int, default=72)
    ap.add_argument("--max-capital", type=float, default=10000.0)
    ap.add_argument("--leverage", type=float, default=1.0)
    ap.add_argument("--min-hold-hours", type=int, default=720)
    ap.add_argument("--trend-filter-enabled", action="store_true")
    ap.add_argument("--trend-ma-fast", type=int, default=168)
    ap.add_argument("--trend-ma-mid", type=int, default=600)
    ap.add_argument("--trend-ma-slow", type=int, default=2376)
    ap.add_argument("--trend-confirm-bars", type=int, default=1)
    ap.add_argument("--bear-spot-return-max", type=float, default=-0.05)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir)
    out_dir = out_root / "experiments" / f"directional_bear_kpi_{int(args.days)}d_{str(args.interval)}"
    out_dir.mkdir(parents=True, exist_ok=True)

    symbols = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    if not symbols:
        raise SystemExit("No symbols")

    feed = BinanceDataFeed()
    rows: list[dict] = []
    for sym in symbols:
        data = feed.fetch_history_sdk(sym, days=int(args.days), interval=str(args.interval))
        if not data:
            continue
        spot_ret = _spot_return(data)
        baseline = _short_baseline_return(data)
        regime = "bear" if float(spot_ret) <= float(args.bear_spot_return_max) else "non_bear"
        base = _run(sym, data, args=args, trend_filter_enabled=False)
        flt = _run(sym, data, args=args, trend_filter_enabled=bool(args.trend_filter_enabled))
        rows.append(
            {
                "symbol": sym,
                "days": int(args.days),
                "interval": str(args.interval),
                "spot_return": float(spot_ret),
                "regime": str(regime),
                "baseline_short_return": float(baseline),
                "baseline_strategy_return": float(base["strategy_return"]),
                "baseline_beta_capture": float(base["beta_capture"]),
                "baseline_trade_count": int(base["trade_count"]),
                "baseline_drawdown_abs": abs(float(base["max_drawdown"])),
                "filtered_enabled": bool(args.trend_filter_enabled),
                "filtered_strategy_return": float(flt["strategy_return"]),
                "filtered_beta_capture": float(flt["beta_capture"]),
                "filtered_trade_count": int(flt["trade_count"]),
                "filtered_drawdown_abs": abs(float(flt["max_drawdown"])),
            }
        )

    def _mean(xs: list[float]) -> float:
        return (sum(xs) / len(xs)) if xs else 0.0

    bear_rows = [r for r in rows if str(r.get("regime")) == "bear"]
    summary = {
        "symbols": symbols,
        "days": int(args.days),
        "interval": str(args.interval),
        "bear_spot_return_max": float(args.bear_spot_return_max),
        "n_symbols_total": len(rows),
        "n_symbols_bear": len(bear_rows),
        "bear_mean_baseline_beta": _mean([float(r.get("baseline_beta_capture", 0.0) or 0.0) for r in bear_rows]),
        "bear_mean_filtered_beta": _mean([float(r.get("filtered_beta_capture", 0.0) or 0.0) for r in bear_rows]),
        "bear_mean_baseline_drawdown_abs": _mean([float(r.get("baseline_drawdown_abs", 0.0) or 0.0) for r in bear_rows]),
        "bear_mean_filtered_drawdown_abs": _mean([float(r.get("filtered_drawdown_abs", 0.0) or 0.0) for r in bear_rows]),
        "bear_mean_baseline_trade_count": _mean([float(r.get("baseline_trade_count", 0.0) or 0.0) for r in bear_rows]),
        "bear_mean_filtered_trade_count": _mean([float(r.get("filtered_trade_count", 0.0) or 0.0) for r in bear_rows]),
        "bear_mean_baseline_strategy_return": _mean([float(r.get("baseline_strategy_return", 0.0) or 0.0) for r in bear_rows]),
        "bear_mean_filtered_strategy_return": _mean([float(r.get("filtered_strategy_return", 0.0) or 0.0) for r in bear_rows]),
    }

    ts = _utc_ms()
    _write_csv(out_dir / f"bear_kpi_{ts}.csv", rows)
    _write_json(out_dir / f"bear_kpi_{ts}.json", {"ts_ms": ts, "out_dir": str(out_dir).replace("\\", "/"), "summary": summary})
    print(json.dumps({"ok": True, "out_dir": str(out_dir).replace("\\", "/"), "ts_ms": ts}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

