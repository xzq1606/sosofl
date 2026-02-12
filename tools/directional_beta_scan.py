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


def _short_baseline_return(data) -> float:
    if not data:
        return 0.0
    p0 = float(getattr(data[0], "perp_price", 0.0) or 0.0)
    p1 = float(getattr(data[-1], "perp_price", 0.0) or 0.0)
    if p0 <= 0:
        return 0.0
    spot_ret = (p1 - p0) / p0
    return float(-spot_ret)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    ap.add_argument("--symbols-csv", default="")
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
    ap.add_argument("--min-beta", type=float, default=0.8)
    ap.add_argument("--max-drawdown-abs", type=float, default=1.0)
    ap.add_argument("--max-trade-count", type=int, default=999999)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir)
    out_dir = out_root / "experiments" / f"directional_beta_scan_{int(args.days)}d_{str(args.interval)}"
    out_dir.mkdir(parents=True, exist_ok=True)

    symbols_csv = str(args.symbols_csv or "").strip()
    if symbols_csv:
        symbols = _load_symbols_csv(Path(symbols_csv).resolve())
    else:
        symbols = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    if not symbols:
        raise SystemExit("No symbols")

    feed = BinanceDataFeed()
    rows: list[dict] = []
    for sym in symbols:
        data = feed.fetch_history_sdk(sym, days=int(args.days), interval=str(args.interval))
        if not data:
            continue
        baseline = _short_baseline_return(data)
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
            execution_seed=f"directional_beta_scan_{sym}_{args.days}d_{args.execution_mode}",
        )
        engine.run(data)
        rep = engine.accountant.generate_report()
        r = rep.to_dict(orient="records")[0] if (rep is not None and not rep.empty) else {}
        net = float(r.get("Net ReturnPct", 0.0) or 0.0)
        dd = float(r.get("Max Drawdown", 0.0) or 0.0)
        tc = int(float(r.get("Trade Count", 0.0) or 0.0))
        beta = (net / baseline) if baseline > 0 else 0.0
        rows.append(
            {
                "symbol": sym,
                "days": int(args.days),
                "interval": str(args.interval),
                "execution_mode": str(args.execution_mode),
                "trend_filter_enabled": bool(args.trend_filter_enabled),
                "trend_ma_fast": int(args.trend_ma_fast),
                "trend_ma_mid": int(args.trend_ma_mid),
                "trend_ma_slow": int(args.trend_ma_slow),
                "trend_confirm_bars": int(args.trend_confirm_bars),
                "short_baseline_return": float(baseline),
                "strategy_return": float(net),
                "beta_capture": float(beta),
                "max_drawdown": float(dd),
                "trade_count": int(tc),
            }
        )

    if not rows:
        raise SystemExit("No results")

    ts = _utc_ms()
    rows_sorted = sorted(rows, key=lambda x: float(x.get("beta_capture", 0.0) or 0.0), reverse=True)
    scan_csv = out_dir / f"beta_scan_{ts}.csv"
    _write_csv(scan_csv, rows_sorted)

    min_beta = float(args.min_beta or 0.0)
    max_dd_abs = float(args.max_drawdown_abs or 1.0)
    max_tc = int(args.max_trade_count or 0)
    whitelist = []
    for r in rows_sorted:
        beta = float(r.get("beta_capture", 0.0) or 0.0)
        dd = abs(float(r.get("max_drawdown", 0.0) or 0.0))
        tc = int(r.get("trade_count", 0) or 0)
        if beta >= min_beta and dd <= max_dd_abs and tc <= max_tc:
            whitelist.append({"Symbol": str(r.get("symbol", ""))})

    wl_csv = out_dir / f"symbols_whitelist_{ts}.csv"
    _write_csv(wl_csv, whitelist, fieldnames=["Symbol"])
    _write_json(
        out_dir / f"beta_scan_summary_{ts}.json",
        {
            "ts_ms": ts,
            "out_dir": str(out_dir).replace("\\", "/"),
            "scan_csv": str(scan_csv).replace("\\", "/"),
            "whitelist_csv": str(wl_csv).replace("\\", "/"),
            "filters": {"min_beta": min_beta, "max_drawdown_abs": max_dd_abs, "max_trade_count": max_tc},
            "total_symbols": len(rows_sorted),
            "whitelist_symbols": len(whitelist),
        },
    )
    print(json.dumps({"scan_csv": str(scan_csv).replace("\\", "/"), "whitelist_csv": str(wl_csv).replace("\\", "/")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

