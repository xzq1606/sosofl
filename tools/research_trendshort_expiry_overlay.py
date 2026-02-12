from __future__ import annotations

import argparse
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
from src.strategies.trend_short import TrendShortConfig
from src.strategies.trend_short_expiry_overlay import TrendShortExpiryOverlayConfig, TrendShortExpiryOverlayStrategy
from src.signals.options_expiry_overlay import OptionsExpiryOverlayConfig


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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


def _symbols_from_cfg(cfg: dict) -> list[str]:
    xs = cfg.get("symbols", [])
    if isinstance(xs, list):
        out = [str(s).strip() for s in xs if str(s).strip()]
        return out
    raw = str(cfg.get("symbols", "") or "").strip()
    if raw:
        return [s.strip() for s in raw.split(",") if s.strip()]
    return []


def _overlay_cfg_from_dict(d: dict) -> OptionsExpiryOverlayConfig:
    if not isinstance(d, dict):
        return OptionsExpiryOverlayConfig()
    return OptionsExpiryOverlayConfig(
        expiry_window_hours=float(d.get("expiry_window_hours", 48.0) or 48.0),
        reduce_risk_on_window=bool(d.get("reduce_risk_on_window", True)),
        max_notional_multiplier_on_window=float(d.get("max_notional_multiplier_on_window", 0.6) or 0.6),
        leverage_multiplier_on_window=float(d.get("leverage_multiplier_on_window", 0.8) or 0.8),
        stop_tighten_multiplier_on_window=float(d.get("stop_tighten_multiplier_on_window", 1.2) or 1.2),
        enable_gating=bool(d.get("enable_gating", True)),
        gating_logic=str(d.get("gating_logic", "any") or "any"),
        min_abs_return_1h_for_action=float(d.get("min_abs_return_1h_for_action", 0.01) or 0.01),
        min_range_1h_for_action=float(d.get("min_range_1h_for_action", 0.0) or 0.0),
        min_abs_funding_z_for_action=float(d.get("min_abs_funding_z_for_action", 0.0) or 0.0),
        enhance_risk_on_window=bool(d.get("enhance_risk_on_window", False)),
        max_notional_multiplier_on_window_enhance=float(d.get("max_notional_multiplier_on_window_enhance", 1.2) or 1.2),
        leverage_multiplier_on_window_enhance=float(d.get("leverage_multiplier_on_window_enhance", 1.1) or 1.1),
    )


def run_one(output_root: Path, cfg: dict, run_id: str) -> dict:
    research_dir = output_root / "research_runs" / run_id
    research_dir.mkdir(parents=True, exist_ok=True)

    base_cfg_path = Path(str(cfg.get("base_cfg", "configs/research_trendshort_minimal.json"))).resolve()
    base = _read_json(base_cfg_path)

    offline = bool(base.get("offline", True))
    cache_dir = str(base.get("data_cache_dir", "") or "").strip()
    if cache_dir:
        os.environ["BINANCE_DATA_CACHE_DIR"] = cache_dir
    if offline:
        os.environ["BINANCE_OFFLINE"] = "1"

    days = int(base.get("days", 90) or 90)
    interval = str(base.get("interval", "1h") or "1h")
    execution_mode = str(base.get("execution_mode", "dynamic") or "dynamic").strip()

    cost = base.get("cost_model", {}) if isinstance(base.get("cost_model", {}), dict) else {}
    strat_cfg = base.get("strategy", {}) if isinstance(base.get("strategy", {}), dict) else {}
    port = base.get("portfolio", {}) if isinstance(base.get("portfolio", {}), dict) else {}

    maker_slip = float(cost.get("maker_slippage_bps", 0.5) or 0.5)
    taker_slip = float(cost.get("taker_slippage_bps", 2.0) or 2.0)
    maker_fill = float(cost.get("maker_fill_ratio", 0.6) or 0.6)
    base_maker_fill = float(cost.get("base_maker_fill_ratio", 0.8) or 0.8)
    deadband_bps = float(cost.get("rebalance_deadband_bps", 30.0) or 30.0)
    min_notional = float(cost.get("min_notional_diff", 5.0) or 5.0)
    fee_bps_add = float(cost.get("fee_bps_add", 0.0) or 0.0)
    slippage_bps_add = float(cost.get("slippage_bps_add", 0.0) or 0.0)

    max_capital = float(port.get("max_capital", 10000.0) or 10000.0)
    leverage = float(port.get("leverage", 1.0) or 1.0)

    symbols = _symbols_from_cfg(base)
    if not symbols:
        raise SystemExit("No symbols in base cfg")

    cal_path = str(cfg.get("calendar_path", "configs/options_expiry_calendar.json") or "configs/options_expiry_calendar.json")
    expiry_window_hours = float(cfg.get("expiry_window_hours", 48.0) or 48.0)
    overlay_cfg = _overlay_cfg_from_dict(cfg.get("overlay", {}))

    feed = BinanceDataFeed()
    summaries = []
    for sym in symbols:
        data = feed.fetch_history_sdk(sym, days=int(days), interval=str(interval))
        if not data:
            summaries.append({"ts_ms": _utc_ms(), "symbol": sym, "ok": False, "error": "no_market_data", "days": int(days), "interval": interval})
            continue

        base_strat = TrendShortConfig(
            symbol=sym,
            fast_window=int(strat_cfg.get("fast_window", 24) or 24),
            slow_window=int(strat_cfg.get("slow_window", 72) or 72),
            atr_window=int(strat_cfg.get("atr_window", 48) or 48),
            atr_stop_mult=float(strat_cfg.get("atr_stop_mult", 3.0) or 3.0),
            adx_window=int(strat_cfg.get("adx_window", 14) or 14),
            min_adx=float(strat_cfg.get("min_adx", 0.0) or 0.0),
            max_capital=float(max_capital),
            leverage=float(leverage),
            min_hold_hours=int(strat_cfg.get("min_hold_hours", 8) or 8),
            max_funding_pay_rate=float(strat_cfg.get("max_funding_pay_rate", 0.00005) or 0.00005),
            trade_only_on_funding_time=bool(strat_cfg.get("trade_only_on_funding_time", False)),
            hysteresis_bps=float(strat_cfg.get("hysteresis_bps", 0.0) or 0.0),
        )
        strat = TrendShortExpiryOverlayStrategy(TrendShortExpiryOverlayConfig(base=base_strat, calendar_path=cal_path, expiry_window_hours=expiry_window_hours, overlay=overlay_cfg))

        engine = (
            BacktestEngine(
                strat,
                initial_cash=float(max_capital),
                dynamic_execution=True,
                base_maker_fill_ratio=float(base_maker_fill),
                vol_ema_alpha=0.05,
                vol_to_maker_k=50.0,
                maker_slippage_bps=float(maker_slip),
                taker_slippage_bps=float(taker_slip),
                maker_slippage_vol_mult=0.1,
                taker_slippage_vol_mult=0.3,
                maker_slippage_bps_cap=1.0,
                taker_slippage_bps_cap=3.0,
                fee_bps_add=float(fee_bps_add),
                slippage_bps_add=float(slippage_bps_add),
                execution_seed=f"trendshort_expiry_overlay_{sym}_{days}d_dyn",
                rebalance_deadband_bps=float(deadband_bps),
                min_notional_diff=float(min_notional),
            )
            if execution_mode == "dynamic"
            else BacktestEngine(
                strat,
                initial_cash=float(max_capital),
                dynamic_execution=False,
                maker_fill_ratio=float(maker_fill),
                maker_slippage_bps=float(maker_slip),
                taker_slippage_bps=float(taker_slip),
                fee_bps_add=float(fee_bps_add),
                slippage_bps_add=float(slippage_bps_add),
                execution_seed=f"trendshort_expiry_overlay_{sym}_{days}d_static",
                rebalance_deadband_bps=float(deadband_bps),
                min_notional_diff=float(min_notional),
            )
        )
        engine.run(data)
        rep = engine.accountant.generate_report()
        prefix = research_dir / f"{sym.replace('/', '_')}_{int(_utc_ms())}"
        engine.accountant.to_csv(str(prefix))
        row = rep.to_dict(orient="records")[0] if (rep is not None and not rep.empty) else {}
        summary = {"ts_ms": _utc_ms(), "symbol": sym, "ok": True, "csv_prefix": str(prefix).replace("\\", "/"), "metrics": row}
        _write_json(prefix.with_suffix(".backtest_summary.json"), summary)
        summaries.append(summary)

    ok_syms = [s for s in summaries if bool(s.get("ok", False))]
    returns = []
    for s in ok_syms:
        m = s.get("metrics", {}) if isinstance(s.get("metrics", {}), dict) else {}
        try:
            returns.append(float(m.get("Net ReturnPct", 0.0) or 0.0))
        except Exception:
            continue
    aggregate = {
        "symbols_total": len(summaries),
        "symbols_ok": len(ok_syms),
        "mean_return_pct": (sum(returns) / len(returns)) if returns else 0.0,
        "p10_return_pct": _percentile(returns, 10.0),
        "p50_return_pct": _percentile(returns, 50.0),
        "p90_return_pct": _percentile(returns, 90.0),
        "min_return_pct": min(returns) if returns else 0.0,
        "max_return_pct": max(returns) if returns else 0.0,
    }

    out = {
        "ts_ms": _utc_ms(),
        "kind": "TREND_SHORT_EXPIRY_OVERLAY_BACKTEST",
        "run_id": run_id,
        "output_dir": str(output_root).replace("\\", "/"),
        "research_dir": str(research_dir).replace("\\", "/"),
        "cfg": {"base_cfg": str(base_cfg_path).replace("\\", "/"), **cfg},
        "aggregate": aggregate,
        "summaries": summaries,
    }
    _write_json(research_dir / "backtest_report.json", out)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/research_trendshort_expiry_overlay.json")
    ap.add_argument("--run-id", default="")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir).resolve()
    cfg = _read_json(Path(str(args.cfg)).resolve())
    run_id = str(args.run_id or "").strip() or time.strftime("%Y%m%d_%H%M%S", time.gmtime())

    rep = run_one(out_root, cfg, run_id)
    print(json.dumps({"ok": True, "report": str(Path(rep["research_dir"]) / "backtest_report.json")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
