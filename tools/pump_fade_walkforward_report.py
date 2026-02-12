from __future__ import annotations

import argparse
import csv
import json
import math
import os
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path

from src.core.backtest_engine import BacktestEngine
from src.core.data_feed import BinanceDataFeed
from src.strategies.pump_fade_short import PumpFadeShortConfig, PumpFadeShortStrategy


def _now_ms() -> int:
    return int(time.time() * 1000)


def _as_dict(x: object) -> dict:
    if is_dataclass(x):
        return asdict(x)
    if isinstance(x, dict):
        return x
    return {}


def _to_f(x: object, default: float = 0.0) -> float:
    try:
        v = float(x)
        return float(v) if math.isfinite(v) else float(default)
    except Exception:
        return float(default)


def _read_symbols_csv(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="ignore")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    if lines[0].strip().lower() == "symbol":
        lines = lines[1:]
    return [ln.strip() for ln in lines if ln.strip()]


def _split_floats(s: str) -> list[float]:
    out: list[float] = []
    for part in str(s or "").split(","):
        try:
            v = float(part.strip())
        except Exception:
            continue
        if math.isfinite(v):
            out.append(float(v))
    return out


def _split_ints(s: str) -> list[int]:
    out: list[int] = []
    for part in str(s or "").split(","):
        try:
            v = int(float(part.strip()))
        except Exception:
            continue
        out.append(int(v))
    return out


def _slice_data(data: list, start_i: int, end_i: int) -> list:
    start_i = max(0, int(start_i))
    end_i = min(len(data), int(end_i))
    if end_i <= start_i:
        return []
    return data[start_i:end_i]


def _report_to_dict(df) -> dict:
    try:
        if df is None or getattr(df, "empty", False):
            return {}
        row = df.iloc[0].to_dict()
        return {str(k): row[k] for k in row}
    except Exception:
        return {}


def _run_backtest(symbol: str, data: list, cfg: PumpFadeShortConfig, *, dynamic_execution: bool, fee_bps_add: float, slippage_bps_add: float, stop_bps_sim: float) -> dict:
    strat = PumpFadeShortStrategy(cfg)
    engine = BacktestEngine(
        strat,
        initial_cash=float(cfg.max_capital),
        dynamic_execution=bool(dynamic_execution),
        fee_bps_add=float(fee_bps_add),
        slippage_bps_add=float(slippage_bps_add),
        execution_seed=f"pump_fade_wf_{symbol}",
        stop_bps_sim=float(stop_bps_sim or 0.0),
    )
    engine.run(data)
    rep = _report_to_dict(engine.accountant.generate_report())
    rep["StopEvents"] = len(getattr(engine, "stop_events", []) or [])
    return rep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="")
    ap.add_argument("--symbols-csv", default="")
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--interval", default="4h")
    ap.add_argument("--folds", type=int, default=6)
    ap.add_argument("--train-ratio", type=float, default=0.7)
    ap.add_argument("--dynamic-execution", action="store_true")
    ap.add_argument("--stop-bps-sim", type=float, default=0.0)
    ap.add_argument("--pump-lookbacks", default="12")
    ap.add_argument("--pump-thresholds", default="0.12,0.15,0.2")
    ap.add_argument("--fade-thresholds", default="0.10,0.12")
    ap.add_argument("--score-thresholds", default="50,60,70")
    ap.add_argument("--hold-bars", type=int, default=12)
    ap.add_argument("--recency-bars", type=int, default=24)
    ap.add_argument("--leverage", type=float, default=1.0)
    ap.add_argument("--cost-levels", default="8,12,20", help="round-trip bps levels; mapped to fee_bps_add+slippage_bps_add")
    ap.add_argument("--out-json", default="")
    ap.add_argument("--out-csv", default="")
    args = ap.parse_args()

    symbols: list[str] = []
    if str(args.symbols_csv or "").strip():
        symbols.extend(_read_symbols_csv(Path(str(args.symbols_csv)).resolve()))
    if str(args.symbols or "").strip():
        symbols.extend([s.strip() for s in str(args.symbols).split(",") if s.strip()])
    symbols = list(dict.fromkeys([s for s in symbols if str(s or "").strip()]))
    if not symbols:
        raise SystemExit("missing symbols")

    pump_lookbacks = _split_ints(str(args.pump_lookbacks))
    pump_thrs = _split_floats(str(args.pump_thresholds))
    fade_thrs = _split_floats(str(args.fade_thresholds))
    score_thrs = _split_floats(str(args.score_thresholds))
    cost_levels = _split_floats(str(args.cost_levels))
    folds = max(3, int(args.folds))
    train_ratio = float(min(0.9, max(0.5, float(args.train_ratio))))

    feed = BinanceDataFeed()
    all_data: dict[str, list] = {}
    for s in symbols:
        all_data[s] = feed.fetch_history_sdk(s, days=int(args.days), interval=str(args.interval))

    results = []
    for cost_bps in cost_levels:
        fee_bps_add = float(cost_bps) * 0.5
        slip_bps_add = float(cost_bps) * 0.5
        for plb in pump_lookbacks:
            for pthr in pump_thrs:
                for fthr in fade_thrs:
                    for sth in score_thrs:
                        fold_rows = []
                        test_returns = []
                        test_dds = []
                        test_trades = []
                        for sym in symbols:
                            data = all_data.get(sym) or []
                            n = len(data)
                            if n < 200:
                                continue
                            fold_size = max(20, n // folds)
                            for k in range(folds - 1):
                                end_train = int((k + 1) * fold_size)
                                end_test = int((k + 2) * fold_size)
                                if end_test > n:
                                    break
                                tr = _slice_data(data, 0, end_train)
                                te = _slice_data(data, end_train, end_test)
                                if len(tr) < 80 or len(te) < 40:
                                    continue
                                cfg = PumpFadeShortConfig(
                                    symbol=str(sym),
                                    pump_lookback=int(plb),
                                    pump_return_threshold=float(pthr),
                                    fade_drawdown_threshold=float(fthr),
                                    recency_bars=int(args.recency_bars),
                                    score_threshold=float(sth),
                                    hold_bars=int(args.hold_bars),
                                    max_capital=10000.0,
                                    leverage=float(args.leverage),
                                )
                                rep_tr = _run_backtest(sym, tr, cfg, dynamic_execution=bool(args.dynamic_execution), fee_bps_add=float(fee_bps_add), slippage_bps_add=float(slip_bps_add), stop_bps_sim=float(args.stop_bps_sim))
                                rep_te = _run_backtest(sym, te, cfg, dynamic_execution=bool(args.dynamic_execution), fee_bps_add=float(fee_bps_add), slippage_bps_add=float(slip_bps_add), stop_bps_sim=float(args.stop_bps_sim))
                                fold_rows.append({"symbol": sym, "fold": k, "train": rep_tr, "test": rep_te})
                                test_returns.append(_to_f(rep_te.get("Net ReturnPct", 0.0), 0.0))
                                test_dds.append(abs(_to_f(rep_te.get("Max Drawdown", 0.0), 0.0)))
                                test_trades.append(int(_to_f(rep_te.get("Trade Count", 0.0), 0.0)))

                        if len(test_returns) < max(10, len(symbols) // 2):
                            continue
                        mean_test = float(sum(test_returns) / float(len(test_returns)))
                        mean_dd = float(sum(test_dds) / float(len(test_dds))) if test_dds else 0.0
                        mean_trades = float(sum(test_trades) / float(len(test_trades))) if test_trades else 0.0
                        pnl_to_dd = float(mean_test / mean_dd) if mean_dd > 1e-12 else 0.0
                        results.append(
                            {
                                "interval": str(args.interval),
                                "days": int(args.days),
                                "folds": int(folds),
                                "train_ratio": float(train_ratio),
                                "dynamic_execution": bool(args.dynamic_execution),
                                "stop_bps_sim": float(args.stop_bps_sim),
                                "cost_bps_roundtrip": float(cost_bps),
                                "pump_lookback": int(plb),
                                "pump_return_threshold": float(pthr),
                                "fade_drawdown_threshold": float(fthr),
                                "score_threshold": float(sth),
                                "hold_bars": int(args.hold_bars),
                                "symbols": int(len(symbols)),
                                "test_samples": int(len(test_returns)),
                                "test_mean_return": float(mean_test),
                                "test_mean_abs_dd": float(mean_dd),
                                "test_mean_pnl_to_dd": float(pnl_to_dd),
                                "test_mean_trade_count": float(mean_trades),
                            }
                        )

    results.sort(key=lambda r: float(r.get("test_mean_pnl_to_dd", 0.0)), reverse=True)
    rep = {
        "ts_ms": _now_ms(),
        "schema": "pump_fade_walkforward_report_v1",
        "inputs": {
            "symbols": symbols,
            "days": int(args.days),
            "interval": str(args.interval),
            "folds": int(folds),
            "train_ratio": float(train_ratio),
            "dynamic_execution": bool(args.dynamic_execution),
            "stop_bps_sim": float(args.stop_bps_sim),
            "pump_lookbacks": pump_lookbacks,
            "pump_thresholds": pump_thrs,
            "fade_thresholds": fade_thrs,
            "score_thresholds": score_thrs,
            "hold_bars": int(args.hold_bars),
            "recency_bars": int(args.recency_bars),
            "leverage": float(args.leverage),
            "cost_levels": cost_levels,
        },
        "results": results[:200],
    }

    out_json = str(args.out_json or "").strip()
    if out_json:
        p = Path(out_json).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    out_csv = str(args.out_csv or "").strip()
    if out_csv:
        p = Path(out_csv).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(
                f,
                fieldnames=[
                    "interval",
                    "days",
                    "folds",
                    "dynamic_execution",
                    "cost_bps_roundtrip",
                    "pump_lookback",
                    "pump_return_threshold",
                    "fade_drawdown_threshold",
                    "score_threshold",
                    "hold_bars",
                    "test_samples",
                    "test_mean_return",
                    "test_mean_abs_dd",
                    "test_mean_pnl_to_dd",
                    "test_mean_trade_count",
                ],
            )
            w.writeheader()
            for r in rep["results"]:
                w.writerow({k: r.get(k) for k in w.fieldnames})

    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

