from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from src.core.data_feed import BinanceDataFeed
from src.features.options_expiry import OptionsExpiryFeatureComputer
from src.signals.options_expiry_overlay import OptionsExpiryOverlayConfig, OptionsExpiryRiskOverlay
from tools.net_alpha import effective_cost_bps, exec_risk_penalty_bps, net_score


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _safe_float(x: object, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _funding_z(xs: list[float], window: int) -> float:
    w = max(2, int(window))
    if len(xs) > w:
        xs = xs[-w:]
    if len(xs) < 5:
        return 0.0
    mean = sum(xs) / float(len(xs))
    var = sum((v - mean) ** 2 for v in xs) / float(len(xs) - 1)
    std = var**0.5
    if std <= 1e-12:
        return 0.0
    return (float(xs[-1]) - float(mean)) / float(std)


def _ema(series: list[float], window: int) -> float | None:
    n = int(window)
    if n <= 0 or not series:
        return None
    a = 2.0 / (float(n) + 1.0)
    v = None
    for x in series:
        if v is None:
            v = float(x)
        else:
            v = (a * float(x)) + ((1.0 - a) * float(v))
    return float(v) if v is not None else None


def _std(series: list[float]) -> float:
    xs = [float(x) for x in series if x is not None]
    if len(xs) < 2:
        return 0.0
    m = sum(xs) / float(len(xs))
    var = sum((x - m) ** 2 for x in xs) / float(len(xs) - 1)
    return float(var**0.5)


def _log_returns(closes: list[float]) -> list[float]:
    out: list[float] = []
    if len(closes) < 2:
        return out
    for i in range(1, len(closes)):
        a = float(closes[i - 1] or 0.0)
        b = float(closes[i] or 0.0)
        if a <= 0 or b <= 0:
            continue
        out.append(float(math.log(b / a)))
    return out


def _vol_target_multiplier(closes: list[float], *, window: int, target_vol_1h: float, min_mult: float, max_mult: float) -> tuple[float, dict]:
    w = max(10, int(window))
    xs = closes[-w:] if len(closes) > w else closes
    rets = _log_returns(xs)
    rv = _std(rets)
    tgt = float(target_vol_1h)
    if tgt <= 0 or rv <= 1e-12:
        return 1.0, {"realized_vol_1h": float(rv), "target_vol_1h": float(tgt), "multiplier": 1.0}
    m = float(tgt) / float(rv)
    m = max(float(min_mult), min(float(max_mult), float(m)))
    return float(m), {"realized_vol_1h": float(rv), "target_vol_1h": float(tgt), "multiplier": float(m)}


def _funding_carry_stats(funds: list[float], window: int) -> dict:
    w = max(1, int(window))
    xs = funds[-w:] if len(funds) > w else funds
    pay = [max(0.0, -float(x or 0.0)) for x in xs]
    recv = [max(0.0, float(x or 0.0)) for x in xs]
    pay_mean = float(sum(pay) / float(len(pay))) if pay else 0.0
    recv_mean = float(sum(recv) / float(len(recv))) if recv else 0.0
    last = float(xs[-1] or 0.0) if xs else 0.0
    return {"window": int(w), "last": float(last), "pay_mean": float(pay_mean), "recv_mean": float(recv_mean)}


def _abs_return_1h(closes: list[float]) -> float:
    if len(closes) < 2:
        return 0.0
    prev = float(closes[-2] or 0.0)
    last = float(closes[-1] or 0.0)
    if prev <= 0 or last <= 0:
        return 0.0
    return abs((last / prev) - 1.0)


def _range_1h(highs: list[float], lows: list[float], closes: list[float]) -> float:
    if not highs or not lows or not closes:
        return 0.0
    h = float(highs[-1] or 0.0)
    l = float(lows[-1] or 0.0)
    c = float(closes[-1] or 0.0)
    if c <= 0 or h <= 0 or l <= 0:
        return 0.0
    return max(0.0, (h - l) / c)


def _overlay_multiplier(
    overlay: OptionsExpiryRiskOverlay,
    expiry_computer: OptionsExpiryFeatureComputer,
    symbol: str,
    ts_ms: int,
    absret: float,
    rng: float,
    funding_z: float,
) -> tuple[float, dict]:
    feat = expiry_computer.update(str(symbol), int(ts_ms))
    dec = overlay.update(int(ts_ms), str(symbol), {"expiry": feat, "abs_return_1h": float(absret), "range_1h": float(rng), "funding_z": float(funding_z)})
    meta = dec.meta if isinstance(dec.meta, dict) else {}
    mn = _safe_float(meta.get("max_notional_multiplier", 1.0), 1.0)
    lv = _safe_float(meta.get("leverage_multiplier", 1.0), 1.0)
    m = max(0.0, min(2.0, float(mn), float(lv)))
    meta_out = {**meta, "symbol_multiplier": float(m)}
    return float(m), meta_out


def _load_symbols_from_csv(path: Path) -> list[str]:
    import csv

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


def build_plan(output_dir: str, cfg: dict, symbols: list[str]) -> dict:
    out_root = Path(str(output_dir)).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    net_cfg = cfg.get("net_alpha", {}) if isinstance(cfg.get("net_alpha", {}), dict) else {}
    net_enabled = bool(net_cfg.get("enabled", False))
    cost_bps = None
    cost_meta: dict = {}
    exec_pen_bps = None
    exec_meta: dict = {}
    cost_weight = 0.0
    if net_enabled:
        cost_weight = _safe_float(net_cfg.get("cost_weight", 0.0), 0.0)
        cost_bps, cost_meta = effective_cost_bps(out_root, net_cfg)
        exec_pen_bps, exec_meta = exec_risk_penalty_bps(out_root, net_cfg)

    data_cfg = cfg.get("data", {}) if isinstance(cfg.get("data", {}), dict) else {}
    days = int(data_cfg.get("days", 90) or 90)
    interval = str(data_cfg.get("interval", "1h") or "1h")

    trend_cfg = cfg.get("trend_short", {}) if isinstance(cfg.get("trend_short", {}), dict) else {}
    fast = int(trend_cfg.get("fast_window", 24) or 24)
    slow = int(trend_cfg.get("slow_window", 72) or 72)
    min_spread_bps = float(trend_cfg.get("min_spread_bps_for_entry", 0.0) or 0.0)

    overlay_cfg = cfg.get("overlay", {}) if isinstance(cfg.get("overlay", {}), dict) else {}
    overlay = OptionsExpiryRiskOverlay(
        OptionsExpiryOverlayConfig(
            expiry_window_hours=float(overlay_cfg.get("expiry_window_hours", cfg.get("expiry_window_hours", 48.0)) or 48.0),
            reduce_risk_on_window=bool(overlay_cfg.get("reduce_risk_on_window", True)),
            max_notional_multiplier_on_window=float(overlay_cfg.get("max_notional_multiplier_on_window", 0.6) or 0.6),
            leverage_multiplier_on_window=float(overlay_cfg.get("leverage_multiplier_on_window", 0.8) or 0.8),
            stop_tighten_multiplier_on_window=float(overlay_cfg.get("stop_tighten_multiplier_on_window", 1.2) or 1.2),
            enable_gating=bool(overlay_cfg.get("enable_gating", True)),
            gating_logic=str(overlay_cfg.get("gating_logic", "any") or "any"),
            min_abs_return_1h_for_action=float(overlay_cfg.get("min_abs_return_1h_for_action", 0.01) or 0.01),
            min_range_1h_for_action=float(overlay_cfg.get("min_range_1h_for_action", 0.0) or 0.0),
            min_abs_funding_z_for_action=float(overlay_cfg.get("min_abs_funding_z_for_action", 0.0) or 0.0),
            enhance_risk_on_window=bool(overlay_cfg.get("enhance_risk_on_window", False)),
            max_notional_multiplier_on_window_enhance=float(overlay_cfg.get("max_notional_multiplier_on_window_enhance", 1.2) or 1.2),
            leverage_multiplier_on_window_enhance=float(overlay_cfg.get("leverage_multiplier_on_window_enhance", 1.1) or 1.1),
        )
    )
    calendar_path = str(cfg.get("calendar_path", "configs/options_expiry_calendar.json") or "configs/options_expiry_calendar.json")
    expiry_window_hours = float(cfg.get("expiry_window_hours", 48.0) or 48.0)
    expiry = OptionsExpiryFeatureComputer(calendar_path, window_hours=expiry_window_hours)

    plan_cfg = cfg.get("plan", {}) if isinstance(cfg.get("plan", {}), dict) else {}
    max_positions = int(plan_cfg.get("max_positions", 10) or 10)
    total_capital_budget = float(plan_cfg.get("total_capital_budget", 10000.0) or 10000.0)
    leverage = float(plan_cfg.get("leverage", 1.0) or 1.0)
    maker_prob_threshold = float(plan_cfg.get("maker_prob_threshold", 0.6) or 0.6)
    entry_offset_bps = float(plan_cfg.get("entry_offset_bps", 1.0) or 1.0)
    fallback_offset_bps = float(plan_cfg.get("fallback_offset_bps", 2.0) or 2.0)
    atr_stop_mult = float(plan_cfg.get("atr_stop_mult", 3.0) or 3.0)
    executor_mode = str(plan_cfg.get("executor_mode", "dry_run") or "dry_run")

    funding_z_window = int(cfg.get("funding_z_window", 48) or 48)

    carry_cfg = cfg.get("funding_carry", {}) if isinstance(cfg.get("funding_carry", {}), dict) else {}
    carry_enabled = bool(carry_cfg.get("enabled", True))
    carry_window = int(carry_cfg.get("window", 24) or 24)
    carry_score_weight_bps = float(carry_cfg.get("score_weight_bps", 1.0) or 1.0)
    max_funding_pay_rate = float(carry_cfg.get("max_funding_pay_rate", 0.0005) or 0.0005)
    min_funding_recv_rate = float(carry_cfg.get("min_funding_recv_rate", -1.0) or -1.0)

    vol_cfg = cfg.get("vol_target", {}) if isinstance(cfg.get("vol_target", {}), dict) else {}
    vol_enabled = bool(vol_cfg.get("enabled", True))
    vol_window = int(vol_cfg.get("window", 72) or 72)
    target_vol_1h = float(vol_cfg.get("target_vol_1h", 0.002) or 0.002)
    vol_min_mult = float(vol_cfg.get("min_mult", 0.4) or 0.4)
    vol_max_mult = float(vol_cfg.get("max_mult", 1.2) or 1.2)

    feed = BinanceDataFeed()
    rows: list[dict] = []
    for sym in symbols:
        hist = feed.fetch_history_sdk(str(sym), days=int(days), interval=str(interval))
        if not hist:
            rows.append({"symbol": str(sym), "ok": False, "error": "no_market_data"})
            continue
        closes = [float(md.perp_close or 0.0) if float(md.perp_close or 0.0) > 0 else float(md.perp_price or 0.0) for md in hist]
        highs = [float(md.perp_high or 0.0) for md in hist]
        lows = [float(md.perp_low or 0.0) for md in hist]
        funds = [float(md.funding_rate or 0.0) for md in hist]
        ts_ms = int(hist[-1].timestamp)
        px = float(hist[-1].perp_close or 0.0) if float(hist[-1].perp_close or 0.0) > 0 else float(hist[-1].perp_price or 0.0)
        ema_fast = _ema(closes, int(fast))
        ema_slow = _ema(closes, int(slow))
        if ema_fast is None or ema_slow is None or px <= 0:
            rows.append({"symbol": str(sym), "ok": False, "error": "insufficient_history"})
            continue
        spread_bps = ((float(ema_slow) - float(ema_fast)) / float(px)) * 10000.0
        want_short = (float(ema_fast) < float(ema_slow)) and (float(spread_bps) >= float(min_spread_bps))
        absret = _abs_return_1h(closes)
        rng = _range_1h(highs, lows, closes)
        fz = _funding_z(funds, window=int(funding_z_window))
        overlay_mult, overlay_meta = _overlay_multiplier(overlay, expiry, str(sym), int(ts_ms), float(absret), float(rng), float(fz))
        vol_mult, vol_meta = _vol_target_multiplier(
            closes,
            window=int(vol_window),
            target_vol_1h=float(target_vol_1h),
            min_mult=float(vol_min_mult),
            max_mult=float(vol_max_mult),
        )
        mult = float(overlay_mult) * (float(vol_mult) if vol_enabled else 1.0)
        edge_bps = float(max(0.0, spread_bps)) if want_short else 0.0
        carry = _funding_carry_stats(funds, window=int(carry_window))
        if carry_enabled and want_short:
            if float(carry.get("pay_mean", 0.0) or 0.0) > float(max_funding_pay_rate):
                want_short = False
                edge_bps = 0.0
            if float(min_funding_recv_rate) >= 0 and float(carry.get("recv_mean", 0.0) or 0.0) < float(min_funding_recv_rate):
                want_short = False
                edge_bps = 0.0
        carry_bps = float(carry.get("recv_mean", 0.0) or 0.0) * 10000.0
        if net_enabled and want_short:
            score, score_meta = net_score(edge_bps + (float(carry_score_weight_bps) * float(carry_bps)), multiplier=float(mult), cost_bps=cost_bps, exec_pen_bps=exec_pen_bps, cost_weight=float(cost_weight))
        else:
            score = (float(edge_bps) + (float(carry_score_weight_bps) * float(carry_bps))) * float(mult)
            score_meta = {"edge_bps": edge_bps, "carry_bps": float(carry_bps), "carry_weight": float(carry_score_weight_bps), "multiplier": float(mult)}
        rows.append(
            {
                "symbol": str(sym),
                "ok": True,
                "ts_ms": int(ts_ms),
                "px": float(px),
                "ema_fast": float(ema_fast),
                "ema_slow": float(ema_slow),
                "spread_bps": float(spread_bps),
                "want_short": bool(want_short),
                "abs_return_1h": float(absret),
                "range_1h": float(rng),
                "funding_z": float(fz),
                "funding_carry": carry,
                "multiplier": float(mult),
                "vol_target": vol_meta if vol_enabled else {"enabled": False, **vol_meta},
                "score": float(score),
                "net_alpha": {"enabled": bool(net_enabled), "score_meta": score_meta, "cost_meta": cost_meta, "exec_meta": exec_meta},
                "overlay": overlay_meta,
            }
        )

    tradable = [r for r in rows if bool(r.get("ok", False)) and float(r.get("score", 0.0) or 0.0) > 0]
    tradable.sort(key=lambda x: float(x.get("score", 0.0) or 0.0), reverse=True)
    tradable = tradable[: int(max_positions)] if int(max_positions) > 0 else tradable
    score_sum = sum(float(r.get("score", 0.0) or 0.0) for r in tradable)
    if score_sum <= 0:
        weights = {str(r.get("symbol")): 0.0 for r in tradable}
    else:
        weights = {str(r.get("symbol")): float(r.get("score", 0.0) or 0.0) / float(score_sum) for r in tradable}

    date = datetime.utcnow().strftime("%Y%m%d")
    trade_plan_path = out_root / f"trade_plan_trendshort_expiry_overlay_{date}.csv"
    daily_instructions_path = out_root / f"daily_instructions_trendshort_expiry_overlay_{date}.csv"
    detail_path = out_root / f"trendshort_expiry_overlay_plan_detail_{date}.json"

    df_plan = pd.DataFrame([{"Symbol": s, "Weight": float(weights.get(s, 0.0)), "BaseCapital": float(total_capital_budget)} for s in weights.keys()])
    df_plan.to_csv(trade_plan_path, index=False)
    df_ins = pd.DataFrame(
        {
            "Symbol": list(weights.keys()),
            "MakerProbThreshold": float(maker_prob_threshold),
            "EntryOffsetBps": float(entry_offset_bps),
            "FallbackOffsetBps": float(fallback_offset_bps),
            "AtrStopMult": float(atr_stop_mult),
        }
    )
    df_ins.to_csv(daily_instructions_path, index=False)

    prev_path = out_root / "execution_plan_latest.csv"
    prev_weights: dict[str, float] = {}
    if prev_path.exists():
        try:
            df_prev = pd.read_csv(prev_path)
            if not df_prev.empty and "Symbol" in df_prev.columns and "Weight" in df_prev.columns:
                for _, r in df_prev.iterrows():
                    prev_weights[str(r.get("Symbol", "") or "")] = float(_safe_float(r.get("Weight", 0.0), 0.0))
        except Exception:
            prev_weights = {}
    turnover_l1 = 0.0
    if prev_weights:
        all_syms = set(prev_weights.keys()).union(set(weights.keys()))
        turnover_l1 = float(sum(abs(float(weights.get(s, 0.0)) - float(prev_weights.get(s, 0.0))) for s in all_syms)) / 2.0
    w_list = [float(weights.get(s, 0.0)) for s in weights.keys()]
    pairs = sorted([(s, float(weights.get(s, 0.0))) for s in weights.keys()], key=lambda x: float(x[1]), reverse=True)
    quality = {
        "symbols": int(len(weights)),
        "sum_weight": float(sum(w_list)),
        "max_weight": float(max(w_list) if w_list else 0.0),
        "hhi": float(sum(float(w) ** 2 for w in w_list)),
        "top5": [{"symbol": a, "weight": float(b)} for a, b in pairs[:5]],
        "prev_plan_path": prev_path.as_posix() if prev_weights else None,
        "turnover_l1": float(turnover_l1),
    }

    detail = {
        "ts_ms": int(time.time() * 1000),
        "date": date,
        "output_dir": out_root.as_posix(),
        "selected": list(weights.keys()),
        "weights": weights,
        "params": {
            "data": {"days": int(days), "interval": str(interval)},
            "trend_short": {"fast_window": int(fast), "slow_window": int(slow), "min_spread_bps_for_entry": float(min_spread_bps)},
            "funding_z_window": int(funding_z_window),
            "plan": {"max_positions": int(max_positions), "total_capital_budget": float(total_capital_budget), "leverage": float(leverage), "executor_mode": str(executor_mode)},
            "calendar_path": str(calendar_path),
            "expiry_window_hours": float(expiry_window_hours),
            "overlay": overlay_cfg,
            "net_alpha": net_cfg,
            "funding_carry": carry_cfg,
            "vol_target": vol_cfg,
        },
        "plan_quality": quality,
        "universe": rows,
    }
    detail_path.write_text(json.dumps(detail, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    os.environ["OUTPUT_DIR"] = str(out_root)
    os.environ["TRADE_PLAN"] = str(trade_plan_path)
    os.environ["DAILY_INSTRUCTIONS"] = str(daily_instructions_path)
    os.environ["TOTAL_CAPITAL_BUDGET"] = str(float(total_capital_budget))
    os.environ["LEVERAGE"] = str(float(leverage))
    os.environ["EXECUTOR_MODE"] = str(executor_mode)

    from run_execution_plan import main as run_execution_plan

    execution_plan_path = str(run_execution_plan())
    return {
        "ok": True,
        "output_dir": out_root.as_posix(),
        "trade_plan": trade_plan_path.as_posix(),
        "daily_instructions": daily_instructions_path.as_posix(),
        "detail": detail_path.as_posix(),
        "execution_plan": execution_plan_path,
        "selected": list(weights.keys()),
        "weights": weights,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/trendshort_expiry_overlay_plan_gen.json")
    ap.add_argument("--whitelist-csv", default="")
    ap.add_argument("--symbols", default="BTC/USDT,ETH/USDT")
    ap.add_argument("--max-positions", type=int, default=-1)
    ap.add_argument("--total-capital-budget", type=float, default=-1.0)
    ap.add_argument("--leverage", type=float, default=-1.0)
    ap.add_argument("--executor-mode", default="")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    cfg = _read_json(Path(str(args.cfg)).resolve())
    plan_cfg = cfg.get("plan", {}) if isinstance(cfg.get("plan", {}), dict) else {}
    if int(args.max_positions) > 0:
        plan_cfg = {**plan_cfg, "max_positions": int(args.max_positions)}
        cfg = {**cfg, "plan": plan_cfg}
    if float(args.total_capital_budget) > 0:
        plan_cfg = {**plan_cfg, "total_capital_budget": float(args.total_capital_budget)}
        cfg = {**cfg, "plan": plan_cfg}
    if float(args.leverage) > 0:
        plan_cfg = {**plan_cfg, "leverage": float(args.leverage)}
        cfg = {**cfg, "plan": plan_cfg}
    if str(args.executor_mode or "").strip():
        plan_cfg = {**plan_cfg, "executor_mode": str(args.executor_mode).strip()}
        cfg = {**cfg, "plan": plan_cfg}

    wl = str(args.whitelist_csv or "").strip()
    if wl:
        symbols = _load_symbols_from_csv(Path(wl).resolve())
    else:
        symbols = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    symbols = [s for s in symbols if s]
    if not symbols:
        raise SystemExit("No symbols")

    res = build_plan(output_dir, cfg, symbols)
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
