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


def _parse_int_list(s: str) -> list[int]:
    out: list[int] = []
    for x in str(s or "").split(","):
        x = x.strip()
        if not x:
            continue
        out.append(int(float(x)))
    return out


def _parse_ma_sets(s: str) -> list[tuple[int, int, int]]:
    sets: list[tuple[int, int, int]] = []
    for part in str(s or "").split(";"):
        part = part.strip()
        if not part:
            continue
        xs = _parse_int_list(part)
        if len(xs) != 3:
            raise SystemExit(f"bad ma set: {part} (expect fast,mid,slow)")
        sets.append((int(xs[0]), int(xs[1]), int(xs[2])))
    return sets


def _short_baseline_return(data) -> float:
    if not data:
        return 0.0
    p0 = float(getattr(data[0], "perp_price", 0.0) or 0.0)
    p1 = float(getattr(data[-1], "perp_price", 0.0) or 0.0)
    if p0 <= 0:
        return 0.0
    spot_ret = (p1 - p0) / p0
    return float(-spot_ret)


def _run_one(
    sym: str,
    data,
    *,
    days: int,
    interval: str,
    execution_mode: str,
    max_capital: float,
    leverage: float,
    min_hold_hours: int,
    fast_window: int,
    slow_window: int,
    trend_filter_enabled: bool,
    trend_ma_fast: int,
    trend_ma_mid: int,
    trend_ma_slow: int,
    trend_confirm_bars: int,
) -> dict:
    cfg = TrendDirectionalPerpConfig(
        symbol=sym,
        fast_window=int(fast_window),
        slow_window=int(slow_window),
        max_capital=float(max_capital),
        leverage=float(leverage),
        min_hold_hours=int(min_hold_hours),
        allow_long=False,
        allow_short=True,
        trend_filter_enabled=bool(trend_filter_enabled),
        trend_ma_fast=int(trend_ma_fast),
        trend_ma_mid=int(trend_ma_mid),
        trend_ma_slow=int(trend_ma_slow),
        trend_confirm_bars=int(trend_confirm_bars),
    )
    strat = TrendDirectionalPerpStrategy(cfg)
    engine = BacktestEngine(
        strat,
        initial_cash=float(max_capital),
        dynamic_execution=(str(execution_mode) == "dynamic"),
        execution_seed=f"trenddir_scan_{sym}_{days}d_{execution_mode}_{trend_filter_enabled}_{trend_ma_fast}_{trend_confirm_bars}",
    )
    engine.run(data)
    rep = engine.accountant.generate_report()
    row = rep.to_dict(orient="records")[0] if (rep is not None and not rep.empty) else {}
    net = float(row.get("Net ReturnPct", 0.0) or 0.0)
    dd = float(row.get("Max Drawdown", 0.0) or 0.0)
    tc = int(float(row.get("Trade Count", 0.0) or 0.0))
    baseline = _short_baseline_return(data)
    beta = (net / baseline) if baseline > 0 else 0.0
    return {
        "symbol": sym,
        "days": int(days),
        "interval": str(interval),
        "execution_mode": str(execution_mode),
        "fast_window": int(fast_window),
        "slow_window": int(slow_window),
        "min_hold_hours": int(min_hold_hours),
        "trend_filter_enabled": bool(trend_filter_enabled),
        "trend_ma_fast": int(trend_ma_fast),
        "trend_ma_mid": int(trend_ma_mid),
        "trend_ma_slow": int(trend_ma_slow),
        "trend_confirm_bars": int(trend_confirm_bars),
        "short_baseline_return": float(baseline),
        "strategy_return": float(net),
        "beta_capture": float(beta),
        "max_drawdown": float(dd),
        "trade_count": int(tc),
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
    ap.add_argument("--ma-sets", default="168,600,2376;240,720,2880")
    ap.add_argument("--confirm-bars", default="1,3")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir)
    out_dir = out_root / "experiments" / f"directional_trend_filter_scan_{int(args.days)}d_{str(args.interval)}"
    out_dir.mkdir(parents=True, exist_ok=True)

    symbols = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    if not symbols:
        raise SystemExit("No symbols")

    ma_sets = _parse_ma_sets(str(args.ma_sets))
    if len(ma_sets) < 2:
        raise SystemExit("Need 2 ma sets for 2x2 scan")
    confirm_bars = _parse_int_list(str(args.confirm_bars))
    if len(confirm_bars) < 2:
        raise SystemExit("Need 2 confirm-bars values for 2x2 scan")

    feed = BinanceDataFeed()
    data_map = {}
    for sym in symbols:
        data_map[sym] = feed.fetch_history_sdk(sym, days=int(args.days), interval=str(args.interval))

    rows: list[dict] = []
    base_rows = []
    for sym in symbols:
        data = data_map.get(sym) or []
        if not data:
            continue
        r0 = _run_one(
            sym,
            data,
            days=int(args.days),
            interval=str(args.interval),
            execution_mode=str(args.execution_mode),
            max_capital=float(args.max_capital),
            leverage=float(args.leverage),
            min_hold_hours=int(args.min_hold_hours),
            fast_window=int(args.fast_window),
            slow_window=int(args.slow_window),
            trend_filter_enabled=False,
            trend_ma_fast=int(ma_sets[0][0]),
            trend_ma_mid=int(ma_sets[0][1]),
            trend_ma_slow=int(ma_sets[0][2]),
            trend_confirm_bars=int(confirm_bars[0]),
        )
        base_rows.append(r0)

    def _mean(xs: list[float]) -> float:
        return (sum(xs) / len(xs)) if xs else 0.0

    base_beta = _mean([float(r.get("beta_capture", 0.0) or 0.0) for r in base_rows])
    base_dd = _mean([abs(float(r.get("max_drawdown", 0.0) or 0.0)) for r in base_rows])

    for ma in ma_sets[:2]:
        for cb in confirm_bars[:2]:
            for sym in symbols:
                data = data_map.get(sym) or []
                if not data:
                    continue
                r = _run_one(
                    sym,
                    data,
                    days=int(args.days),
                    interval=str(args.interval),
                    execution_mode=str(args.execution_mode),
                    max_capital=float(args.max_capital),
                    leverage=float(args.leverage),
                    min_hold_hours=int(args.min_hold_hours),
                    fast_window=int(args.fast_window),
                    slow_window=int(args.slow_window),
                    trend_filter_enabled=True,
                    trend_ma_fast=int(ma[0]),
                    trend_ma_mid=int(ma[1]),
                    trend_ma_slow=int(ma[2]),
                    trend_confirm_bars=int(cb),
                )
                rows.append(r)

    cfg_groups = {}
    for r in rows:
        key = (int(r["trend_ma_fast"]), int(r["trend_ma_mid"]), int(r["trend_ma_slow"]), int(r["trend_confirm_bars"]))
        cfg_groups.setdefault(key, []).append(r)

    summary_rows = []
    best = None
    best_reason = ""
    for key, grp in cfg_groups.items():
        mean_beta = _mean([float(x.get("beta_capture", 0.0) or 0.0) for x in grp])
        mean_dd = _mean([abs(float(x.get("max_drawdown", 0.0) or 0.0)) for x in grp])
        beta_drop = (base_beta - mean_beta) / base_beta if base_beta > 0 else 0.0
        dd_improve = (base_dd - mean_dd) / base_dd if base_dd > 0 else 0.0
        item = {
            "trend_ma_fast": int(key[0]),
            "trend_ma_mid": int(key[1]),
            "trend_ma_slow": int(key[2]),
            "trend_confirm_bars": int(key[3]),
            "baseline_mean_beta": float(base_beta),
            "baseline_mean_drawdown_abs": float(base_dd),
            "mean_beta": float(mean_beta),
            "mean_drawdown_abs": float(mean_dd),
            "beta_drop_pct": float(beta_drop * 100.0),
            "drawdown_improve_pct": float(dd_improve * 100.0),
        }
        summary_rows.append(item)
        ok = bool((beta_drop * 100.0) < 5.0 and (dd_improve * 100.0) > 10.0)
        if ok:
            if best is None or float(item["drawdown_improve_pct"]) > float(best["drawdown_improve_pct"]):
                best = item
                best_reason = "criteria_met:max_drawdown_improve"

    if best is None and summary_rows:
        candidates = [x for x in summary_rows if float(x.get("beta_drop_pct", 0.0) or 0.0) <= 5.0 and float(x.get("drawdown_improve_pct", 0.0) or 0.0) >= 0.0]
        if candidates:
            candidates.sort(key=lambda x: (float(x.get("mean_beta", 0.0) or 0.0), float(x.get("drawdown_improve_pct", 0.0) or 0.0)), reverse=True)
            best = candidates[0]
            best_reason = "fallback:beta_drop_ok_and_no_worse_drawdown:max_mean_beta"
        else:
            summary_rows.sort(key=lambda x: float(x.get("mean_beta", 0.0) or 0.0), reverse=True)
            best = summary_rows[0]
            best_reason = "fallback:max_mean_beta"

    ts = _utc_ms()
    _write_csv(out_dir / f"baseline_{ts}.csv", base_rows)
    _write_csv(out_dir / f"scan_{ts}.csv", rows)
    _write_csv(out_dir / f"summary_{ts}.csv", summary_rows)
    _write_json(
        out_dir / f"best_{ts}.json",
        {
            "ts_ms": ts,
            "baseline_mean_beta": base_beta,
            "baseline_mean_drawdown_abs": base_dd,
            "best": best,
            "best_reason": best_reason,
            "criteria": {"beta_drop_lt_pct": 5.0, "drawdown_improve_gt_pct": 10.0},
        },
    )
    print(json.dumps({"ts_ms": ts, "out_dir": str(out_dir).replace("\\", "/"), "best": best}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
