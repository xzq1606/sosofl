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


def _index_by_ts(data) -> dict[int, int]:
    out = {}
    for i, d in enumerate(data or []):
        try:
            out[int(getattr(d, "timestamp", 0) or 0)] = int(i)
        except Exception:
            continue
    return out


def _false_stop_rate_48h(data, stop_events: list[dict], *, window_ms: int) -> tuple[int, int, float, list[dict]]:
    if not data or not stop_events:
        return 0, 0, 0.0, []
    idx = _index_by_ts(data)
    total = 0
    false_n = 0
    details = []
    for ev in stop_events:
        ts = int(ev.get("ts_ms", 0) or 0)
        i0 = idx.get(ts, None)
        if i0 is None:
            continue
        entry = float(ev.get("entry_price", 0.0) or 0.0)
        if entry <= 0:
            continue
        side = str(ev.get("side", "") or "").upper()
        t_end = ts + int(window_ms)
        j = i0
        min_px = None
        max_px = None
        while j < len(data):
            d = data[j]
            t = int(getattr(d, "timestamp", 0) or 0)
            if t > t_end:
                break
            hi = float(getattr(d, "perp_high", 0.0) or 0.0)
            lo = float(getattr(d, "perp_low", 0.0) or 0.0)
            px = float(getattr(d, "perp_price", 0.0) or 0.0)
            if hi <= 0:
                hi = px
            if lo <= 0:
                lo = px
            min_px = lo if min_px is None else min(float(min_px), float(lo))
            max_px = hi if max_px is None else max(float(max_px), float(hi))
            j += 1

        total += 1
        is_false = False
        if side == "BUY":
            if min_px is not None and float(min_px) <= float(entry):
                is_false = True
        elif side == "SELL":
            if max_px is not None and float(max_px) >= float(entry):
                is_false = True
        if is_false:
            false_n += 1
        details.append(
            {
                "ts_ms": ts,
                "symbol": str(ev.get("symbol", "")),
                "side": side,
                "entry_price": float(entry),
                "stop_price": float(ev.get("stop_price", 0.0) or 0.0),
                "min_price_48h": float(min_px) if min_px is not None else None,
                "max_price_48h": float(max_px) if max_px is not None else None,
                "false_stop_48h": bool(is_false),
            }
        )
    rate = (float(false_n) / float(total)) if total > 0 else 0.0
    return total, false_n, rate, details


def _run_symbol(sym: str, data, *, args, stop_bps: float) -> tuple[dict, list[dict]]:
    cfg = TrendDirectionalPerpConfig(
        symbol=sym,
        fast_window=int(args.fast_window),
        slow_window=int(args.slow_window),
        max_capital=float(args.max_capital),
        leverage=float(args.leverage),
        min_hold_hours=int(args.min_hold_hours),
        allow_long=False,
        allow_short=True,
        trend_filter_enabled=bool(args.trend_filter_enabled),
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
        execution_seed=f"directional_stop_{sym}_{args.days}d_{args.execution_mode}_{stop_bps}",
        stop_bps_sim=float(stop_bps),
    )
    engine.run(data)
    rep = engine.accountant.generate_report()
    r = rep.to_dict(orient="records")[0] if (rep is not None and not rep.empty) else {}
    total, false_n, rate, details = _false_stop_rate_48h(data, list(engine.stop_events or []), window_ms=int(args.false_window_hours * 3600 * 1000))
    out = {
        "symbol": sym,
        "stop_bps_sim": float(stop_bps),
        "days": int(args.days),
        "interval": str(args.interval),
        "execution_mode": str(args.execution_mode),
        "trend_filter_enabled": bool(args.trend_filter_enabled),
        "trend_ma_fast": int(args.trend_ma_fast),
        "trend_ma_mid": int(args.trend_ma_mid),
        "trend_ma_slow": int(args.trend_ma_slow),
        "trend_confirm_bars": int(args.trend_confirm_bars),
        "net_return_pct": float(r.get("Net ReturnPct", 0.0) or 0.0),
        "max_drawdown": float(r.get("Max Drawdown", 0.0) or 0.0),
        "trade_count": int(float(r.get("Trade Count", 0.0) or 0.0)),
        "stop_triggers": int(total),
        "false_stops_48h": int(false_n),
        "false_stop_rate_48h": float(rate),
    }
    return out, details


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
    ap.add_argument("--stop-bps-a", type=float, default=500.0)
    ap.add_argument("--stop-bps-b", type=float, default=700.0)
    ap.add_argument("--false-window-hours", type=float, default=48.0)
    ap.add_argument("--threshold-false-rate", type=float, default=0.5)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir)
    out_dir = out_root / "experiments" / f"directional_stop_analysis_{int(args.days)}d_{str(args.interval)}"
    out_dir.mkdir(parents=True, exist_ok=True)

    symbols = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    if not symbols:
        raise SystemExit("No symbols")

    feed = BinanceDataFeed()
    data_map = {}
    for sym in symbols:
        data_map[sym] = feed.fetch_history_sdk(sym, days=int(args.days), interval=str(args.interval))

    ts = _utc_ms()
    rows_a = []
    details_a = []
    for sym in symbols:
        data = data_map.get(sym) or []
        if not data:
            continue
        r, det = _run_symbol(sym, data, args=args, stop_bps=float(args.stop_bps_a))
        rows_a.append(r)
        details_a.extend(det)

    def _mean(xs: list[float]) -> float:
        return (sum(xs) / len(xs)) if xs else 0.0

    mean_false_a = _mean([float(x.get("false_stop_rate_48h", 0.0) or 0.0) for x in rows_a])
    run_b = bool(mean_false_a > float(args.threshold_false_rate))
    rows_b = []
    details_b = []
    if run_b:
        for sym in symbols:
            data = data_map.get(sym) or []
            if not data:
                continue
            r, det = _run_symbol(sym, data, args=args, stop_bps=float(args.stop_bps_b))
            rows_b.append(r)
            details_b.extend(det)

    _write_csv(out_dir / f"stop_{int(args.stop_bps_a)}bps_{ts}.csv", rows_a)
    _write_csv(out_dir / f"stop_{int(args.stop_bps_a)}bps_events_{ts}.csv", details_a)
    if rows_b:
        _write_csv(out_dir / f"stop_{int(args.stop_bps_b)}bps_{ts}.csv", rows_b)
        _write_csv(out_dir / f"stop_{int(args.stop_bps_b)}bps_events_{ts}.csv", details_b)

    _write_json(
        out_dir / f"summary_{ts}.json",
        {
            "ts_ms": ts,
            "out_dir": str(out_dir).replace("\\", "/"),
            "stop_a": float(args.stop_bps_a),
            "stop_b": float(args.stop_bps_b),
            "mean_false_rate_a": float(mean_false_a),
            "ran_b": bool(run_b),
            "threshold_false_rate": float(args.threshold_false_rate),
        },
    )
    print(json.dumps({"out_dir": str(out_dir).replace("\\", "/"), "ran_stop_b": bool(run_b), "mean_false_rate_a": mean_false_a}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

