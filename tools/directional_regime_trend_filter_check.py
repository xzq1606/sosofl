from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.core.backtest_engine import BacktestEngine
from src.core.data_feed import BinanceDataFeed
from src.strategies.trend_directional_perp import TrendDirectionalPerpConfig, TrendDirectionalPerpStrategy


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _write_csv(path: Path, rows: list[dict], fieldnames: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fieldnames is None:
        keys: list[str] = []
        for r in rows:
            for k in r.keys():
                if k not in keys:
                    keys.append(k)
        fieldnames = keys
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fieldnames)
        wr.writeheader()
        for r in rows:
            wr.writerow(r)


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _parse_iso_utc(s: str) -> int:
    x = str(s or "").strip()
    if not x:
        raise SystemExit("empty time")
    if x.endswith("Z"):
        x = x[:-1]
    dt = datetime.fromisoformat(x)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return int(dt.timestamp() * 1000)


def _slice_data(data, start_ms: int, end_ms: int):
    out = []
    for d in data or []:
        ts = int(getattr(d, "timestamp", 0) or 0)
        if ts < int(start_ms) or ts > int(end_ms):
            continue
        out.append(d)
    return out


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


@dataclass(frozen=True)
class Window:
    name: str
    start_ms: int
    end_ms: int


def _run_one(sym: str, data, *, args, trend_filter_enabled: bool) -> dict:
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
        execution_seed=f"trenddir_regime_{sym}_{trend_filter_enabled}_{args.trend_ma_fast}_{args.trend_confirm_bars}",
    )
    engine.run(data)
    rep = engine.accountant.generate_report()
    row = rep.to_dict(orient="records")[0] if (rep is not None and not rep.empty) else {}
    net = float(row.get("Net ReturnPct", 0.0) or 0.0)
    dd = float(row.get("Max Drawdown", 0.0) or 0.0)
    tc = int(float(row.get("Trade Count", 0.0) or 0.0))
    spot_ret = _spot_return(data)
    baseline = _short_baseline_return(data)
    denom = abs(float(baseline))
    beta_signed = (net / denom) if denom > 0 else 0.0
    loss_reduction_pct = ((net - baseline) / denom * 100.0) if (denom > 0 and float(baseline) < 0) else 0.0
    return {
        "symbol": sym,
        "strategy_return": net,
        "spot_return": float(spot_ret),
        "short_baseline_return": float(baseline),
        "beta_capture_signed": float(beta_signed),
        "short_loss_reduction_pct": float(loss_reduction_pct),
        "max_drawdown": dd,
        "trade_count": tc,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--execution-mode", default="dynamic", choices=["dynamic", "static"])
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--window", action="append", default=[], help="name,start_iso,end_iso (UTC), e.g. bull,2024-10-01,2024-11-30")
    ap.add_argument("--fast-window", type=int, default=24)
    ap.add_argument("--slow-window", type=int, default=72)
    ap.add_argument("--max-capital", type=float, default=10000.0)
    ap.add_argument("--leverage", type=float, default=1.0)
    ap.add_argument("--min-hold-hours", type=int, default=720)
    ap.add_argument("--trend-ma-fast", type=int, default=168)
    ap.add_argument("--trend-ma-mid", type=int, default=600)
    ap.add_argument("--trend-ma-slow", type=int, default=2376)
    ap.add_argument("--trend-confirm-bars", type=int, default=1)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir)
    out_dir = out_root / "experiments" / "directional_trend_filter_regime_check"
    out_dir.mkdir(parents=True, exist_ok=True)

    win_specs = list(args.window or [])
    if not win_specs:
        win_specs = [
            "bull,2024-10-01,2024-11-30",
            "range,2024-08-01,2024-09-30",
            "bear,2025-10-01,2025-12-31",
        ]

    windows: list[Window] = []
    for spec in win_specs:
        parts = [p.strip() for p in str(spec).split(",")]
        if len(parts) != 3:
            raise SystemExit(f"bad --window: {spec}")
        name, s0, s1 = parts
        start_ms = _parse_iso_utc(s0)
        end_ms = _parse_iso_utc(s1)
        if end_ms < start_ms:
            raise SystemExit(f"window end before start: {spec}")
        windows.append(Window(name=str(name), start_ms=int(start_ms), end_ms=int(end_ms)))

    symbols = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    if not symbols:
        raise SystemExit("No symbols")

    earliest = min(int(w.start_ms) for w in windows)
    now_ms = _utc_ms()
    days_back = max(1, int((now_ms - earliest) / (24 * 3600 * 1000)) + 3)

    feed = BinanceDataFeed()
    data_map = {}
    for sym in symbols:
        data_map[sym] = feed.fetch_history_sdk(sym, days=int(days_back), interval=str(args.interval))

    ts = _utc_ms()
    per_symbol_rows: list[dict] = []
    regime_rows: list[dict] = []

    for w in windows:
        baseline_items = []
        filtered_items = []
        for sym in symbols:
            full = data_map.get(sym) or []
            sliced = _slice_data(full, int(w.start_ms), int(w.end_ms))
            if not sliced:
                continue
            base = _run_one(sym, sliced, args=args, trend_filter_enabled=False)
            flt = _run_one(sym, sliced, args=args, trend_filter_enabled=True)
            base.update({"window": w.name, "trend_filter_enabled": False})
            flt.update({"window": w.name, "trend_filter_enabled": True})
            baseline_items.append(base)
            filtered_items.append(flt)
            per_symbol_rows.append(
                {
                    "ts_ms": ts,
                    "window": w.name,
                    "symbol": sym,
                    "spot_return": float(base["spot_return"]),
                    "short_baseline_return": float(base["short_baseline_return"]),
                    "baseline_return": float(base["strategy_return"]),
                    "filtered_return": float(flt["strategy_return"]),
                    "baseline_beta_capture_signed": float(base["beta_capture_signed"]),
                    "filtered_beta_capture_signed": float(flt["beta_capture_signed"]),
                    "baseline_short_loss_reduction_pct": float(base["short_loss_reduction_pct"]),
                    "filtered_short_loss_reduction_pct": float(flt["short_loss_reduction_pct"]),
                    "baseline_drawdown": float(base["max_drawdown"]),
                    "filtered_drawdown": float(flt["max_drawdown"]),
                    "baseline_trade_count": int(base["trade_count"]),
                    "filtered_trade_count": int(flt["trade_count"]),
                }
            )

        if not baseline_items or not filtered_items:
            continue

        def _mean(xs: list[float]) -> float:
            return (sum(xs) / len(xs)) if xs else 0.0

        mean_spot = _mean([float(x.get("spot_return", 0.0) or 0.0) for x in baseline_items])
        mean_short_base = _mean([float(x.get("short_baseline_return", 0.0) or 0.0) for x in baseline_items])
        base_ret = _mean([float(x.get("strategy_return", 0.0) or 0.0) for x in baseline_items])
        flt_ret = _mean([float(x.get("strategy_return", 0.0) or 0.0) for x in filtered_items])
        base_beta = _mean([float(x.get("beta_capture_signed", 0.0) or 0.0) for x in baseline_items])
        flt_beta = _mean([float(x.get("beta_capture_signed", 0.0) or 0.0) for x in filtered_items])
        base_loss_red = _mean([float(x.get("short_loss_reduction_pct", 0.0) or 0.0) for x in baseline_items])
        flt_loss_red = _mean([float(x.get("short_loss_reduction_pct", 0.0) or 0.0) for x in filtered_items])
        base_dd = _mean([abs(float(x.get("max_drawdown", 0.0) or 0.0)) for x in baseline_items])
        flt_dd = _mean([abs(float(x.get("max_drawdown", 0.0) or 0.0)) for x in filtered_items])
        base_tc = int(round(_mean([float(x.get("trade_count", 0.0) or 0.0) for x in baseline_items])))
        flt_tc = int(round(_mean([float(x.get("trade_count", 0.0) or 0.0) for x in filtered_items])))
        beta_drop_pct = ((base_beta - flt_beta) / abs(base_beta) * 100.0) if abs(base_beta) > 0 else 0.0
        dd_improve_pct = ((base_dd - flt_dd) / base_dd * 100.0) if base_dd > 0 else 0.0
        tc_change = (float(flt_tc) - float(base_tc)) / float(base_tc) * 100.0 if base_tc > 0 else 0.0
        regime_rows.append(
            {
                "ts_ms": ts,
                "window": w.name,
                "spot_return_mean": float(mean_spot),
                "short_baseline_return_mean": float(mean_short_base),
                "baseline_strategy_return_mean": float(base_ret),
                "filtered_strategy_return_mean": float(flt_ret),
                "baseline_beta_capture_signed_mean": float(base_beta),
                "filtered_beta_capture_signed_mean": float(flt_beta),
                "beta_drop_pct": float(beta_drop_pct),
                "baseline_short_loss_reduction_pct_mean": float(base_loss_red),
                "filtered_short_loss_reduction_pct_mean": float(flt_loss_red),
                "baseline_mean_drawdown_abs": float(base_dd),
                "filtered_mean_drawdown_abs": float(flt_dd),
                "drawdown_improve_pct": float(dd_improve_pct),
                "baseline_mean_trade_count": int(base_tc),
                "filtered_mean_trade_count": int(flt_tc),
                "trade_count_change_pct": float(tc_change),
                "trend_ma_fast": int(args.trend_ma_fast),
                "trend_ma_mid": int(args.trend_ma_mid),
                "trend_ma_slow": int(args.trend_ma_slow),
                "trend_confirm_bars": int(args.trend_confirm_bars),
                "interval": str(args.interval),
                "days_back": int(days_back),
            }
        )

    _write_csv(out_dir / f"regime_summary_{ts}.csv", regime_rows)
    _write_csv(out_dir / f"regime_per_symbol_{ts}.csv", per_symbol_rows)
    _write_json(
        out_dir / f"regime_manifest_{ts}.json",
        {
            "ts_ms": ts,
            "out_dir": str(out_dir).replace("\\", "/"),
            "symbols": symbols,
            "windows": [{"name": w.name, "start_ms": w.start_ms, "end_ms": w.end_ms} for w in windows],
            "trend_params": {
                "trend_ma_fast": int(args.trend_ma_fast),
                "trend_ma_mid": int(args.trend_ma_mid),
                "trend_ma_slow": int(args.trend_ma_slow),
                "trend_confirm_bars": int(args.trend_confirm_bars),
            },
        },
    )
    print(json.dumps({"out_dir": str(out_dir).replace("\\", "/"), "ts_ms": ts}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
