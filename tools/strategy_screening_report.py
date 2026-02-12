from __future__ import annotations

import argparse
import csv
import json
import math
import os
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from src.core.data_feed import BinanceDataFeed


def _now_ms() -> int:
    return int(time.time() * 1000)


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

def _median(xs: list[float]) -> float | None:
    ys = sorted([float(x) for x in xs if math.isfinite(float(x))])
    if not ys:
        return None
    m = len(ys) // 2
    if len(ys) % 2 == 1:
        return float(ys[m])
    return 0.5 * (float(ys[m - 1]) + float(ys[m]))

def _read_jsonl_tail(path: Path, limit: int) -> list[dict]:
    if int(limit) <= 0 or not path.exists():
        return []
    buf: deque[dict] = deque(maxlen=int(limit))
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = str(line).strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                except Exception:
                    continue
                if isinstance(obj, dict):
                    buf.append(obj)
    except Exception:
        return []
    return list(buf)

def _read_exec_quality_daily_tail(out_root: Path, limit: int) -> list[dict]:
    ps = list(out_root.glob("exec_quality_daily_*.json"))
    ps.sort(key=lambda p: p.name)
    ps = ps[-max(1, int(limit)) :] if ps else []
    out: list[dict] = []
    for p in ps:
        obj = _read_json(p)
        if not isinstance(obj, dict) or not obj:
            continue
        m = obj.get("metrics", {}) if isinstance(obj.get("metrics", {}), dict) else {}
        out.append(m if isinstance(m, dict) else {})
    return out

def _exec_risk_penalty_bps(out_root: Path, cost_cfg: dict) -> tuple[float | None, dict]:
    meta: dict = {"enabled": False}
    if not isinstance(cost_cfg, dict) or not cost_cfg:
        return None, meta
    if not bool(cost_cfg.get("use_exec_quality_daily_penalty", False)):
        return None, meta
    meta["enabled"] = True
    lb = int(cost_cfg.get("exec_quality_lookback", 14) or 14)
    rows = _read_exec_quality_daily_tail(out_root, lb)
    if not rows:
        meta["missing"] = True
        return None, meta

    def med_rate(num_key: str, den_key: str) -> float | None:
        xs: list[float] = []
        for r in rows:
            den = max(1, int(r.get(den_key, 0) or 0))
            num = int(r.get(num_key, 0) or 0)
            xs.append(float(num) / float(den))
        return _median(xs)

    timeout_med = _median([_safe_float(r.get("timeout_order_rate", 0.0), 0.0) for r in rows])
    order_err_med = med_rate("order_error_count", "orders")
    cancel_timeout_med = med_rate("order_cancel_timeout_count", "orders")
    dup_med = med_rate("duplicate_order_count", "orders")
    stop_unconf_med = med_rate("stop_duplicate_unconfirmed_count", "orders")

    model = cost_cfg.get("exec_quality_penalty", {}) if isinstance(cost_cfg.get("exec_quality_penalty", {}), dict) else {}

    def penalty_one(metric: str, val: float | None) -> tuple[float, dict]:
        m = model.get(metric, {}) if isinstance(model.get(metric, {}), dict) else {}
        th = m.get("threshold", None)
        slope = m.get("slope_bps_per_unit", None)
        if val is None or th is None or slope is None:
            return 0.0, {"value": val, "threshold": th, "slope": slope, "penalty": 0.0}
        ex = max(0.0, float(val) - float(th))
        pen = float(ex) * float(slope)
        return float(pen), {"value": float(val), "threshold": float(th), "slope": float(slope), "penalty": float(pen)}

    p_timeout, d_timeout = penalty_one("timeout_order_rate", timeout_med)
    p_err, d_err = penalty_one("order_error_rate", order_err_med)
    p_can, d_can = penalty_one("order_cancel_timeout_rate", cancel_timeout_med)
    p_dup, d_dup = penalty_one("duplicate_order_rate", dup_med)
    p_stp, d_stp = penalty_one("stop_duplicate_unconfirmed_rate", stop_unconf_med)

    total = float(p_timeout + p_err + p_can + p_dup + p_stp)
    meta.update(
        {
            "lookback": int(lb),
            "penalty_bps": float(total),
            "details": {
                "timeout_order_rate": d_timeout,
                "order_error_rate": d_err,
                "order_cancel_timeout_rate": d_can,
                "duplicate_order_rate": d_dup,
                "stop_duplicate_unconfirmed_rate": d_stp,
            },
        }
    )
    return float(total), meta

def _live_turnover_cost_bps(out_root: Path, cost_cfg: dict) -> tuple[float | None, dict]:
    meta: dict = {"source": None}
    if not isinstance(cost_cfg, dict) or not cost_cfg:
        return None, meta

    use_cd_events = bool(cost_cfg.get("use_cost_deviation_events", False))
    use_cd = bool(cost_cfg.get("use_cost_deviation_report", False))
    use_m5 = bool(cost_cfg.get("use_m5_exec_quality_report", False))
    which = str(cost_cfg.get("slippage_quantile", "mean") or "mean").strip().lower()
    if which not in {"mean", "p90"}:
        which = "mean"
    meta["slippage_quantile"] = which

    if use_cd_events:
        lb = int(cost_cfg.get("cost_deviation_lookback", 14) or 14)
        xs = _read_jsonl_tail(out_root / "cost_deviation_events.jsonl", max(1, lb))
        fee_series: list[float] = []
        slip_series: list[float] = []
        for cd in xs:
            obs = cd.get("observed", {}) if isinstance(cd.get("observed", {}), dict) else {}
            fb = obs.get("fee_bps", None)
            sb = obs.get("adverse_slippage_bps_mean", None) if which == "mean" else obs.get("adverse_slippage_bps_p90", None)
            if fb is not None:
                fee_series.append(_safe_float(fb, 0.0))
            if sb is not None:
                slip_series.append(_safe_float(sb, 0.0))
        fee_med = _median(fee_series)
        slip_med = _median(slip_series)
        if fee_med is not None or slip_med is not None:
            fee = float(fee_med) if fee_med is not None else 0.0
            slip = float(slip_med) if slip_med is not None else 0.0
            meta.update({"source": "cost_deviation_events.jsonl", "fee_bps": fee_med, "slippage_bps": slip_med, "lookback": lb})
            return float(fee + slip), meta

    if use_cd:
        cd = _read_json(out_root / "cost_deviation_report.json")
        obs = cd.get("observed", {}) if isinstance(cd.get("observed", {}), dict) else {}
        fee_bps = obs.get("fee_bps", None)
        slip_bps = obs.get("adverse_slippage_bps_mean", None) if which == "mean" else obs.get("adverse_slippage_bps_p90", None)
        if fee_bps is not None or slip_bps is not None:
            fee = _safe_float(fee_bps, 0.0) if fee_bps is not None else 0.0
            slip = _safe_float(slip_bps, 0.0) if slip_bps is not None else 0.0
            meta.update({"source": "cost_deviation_report.json", "fee_bps": fee_bps, "slippage_bps": slip_bps})
            return float(fee + slip), meta

    if use_m5:
        m5 = _read_json(out_root / "m5_exec_quality_report.json")
        slip = m5.get("adverse_slippage_bps", {}) if isinstance(m5.get("adverse_slippage_bps", {}), dict) else {}
        slip_bps = slip.get("mean", None) if which == "mean" else slip.get("p90", None)
        if slip_bps is not None:
            exp_fee = _safe_float(cost_cfg.get("m5_expected_fee_bps", 4.0), 4.0)
            meta.update({"source": "m5_exec_quality_report.json", "fee_bps": exp_fee, "slippage_bps": slip_bps})
            return float(exp_fee + _safe_float(slip_bps, 0.0)), meta

    return None, meta

def _effective_turnover_cost_bps(out_root: Path, cost_cfg: dict) -> tuple[float, dict]:
    base = _safe_float((cost_cfg or {}).get("turnover_cost_bps", 2.0), 2.0)
    live, meta = _live_turnover_cost_bps(out_root, cost_cfg)
    exec_pen, exec_meta = _exec_risk_penalty_bps(out_root, cost_cfg)
    eff = float(base)
    if live is not None and math.isfinite(float(live)):
        eff = max(eff, float(live))
    if exec_pen is not None and math.isfinite(float(exec_pen)):
        eff = float(eff) + float(max(0.0, float(exec_pen)))
    min_bps = (cost_cfg or {}).get("min_turnover_cost_bps", None)
    max_bps = (cost_cfg or {}).get("max_turnover_cost_bps", None)
    if min_bps is not None:
        eff = max(float(eff), _safe_float(min_bps, eff))
    if max_bps is not None:
        eff = min(float(eff), _safe_float(max_bps, eff))
    meta["turnover_cost_bps_base"] = float(base)
    meta["turnover_cost_bps_effective"] = float(eff)
    meta["exec_risk_penalty"] = exec_meta
    return float(eff), meta


def _ema_series(xs: list[float], window: int) -> list[float]:
    n = max(1, int(window))
    a = 2.0 / (float(n) + 1.0)
    out: list[float] = []
    v = None
    for x in xs:
        if v is None:
            v = float(x)
        else:
            v = (a * float(x)) + ((1.0 - a) * float(v))
        out.append(float(v))
    return out


def _max_drawdown(equity: list[float]) -> float:
    peak = None
    mdd = 0.0
    for v in equity:
        x = float(v)
        if peak is None or x > float(peak):
            peak = float(x)
        if peak is not None and peak > 0:
            dd = (float(peak) - x) / float(peak)
            if dd > mdd:
                mdd = float(dd)
    return float(mdd)


def _sharpe(returns: list[float], ann_factor: float) -> float:
    xs = [float(x) for x in returns if math.isfinite(float(x))]
    if len(xs) < 20:
        return 0.0
    mu = sum(xs) / float(len(xs))
    var = sum((x - mu) ** 2 for x in xs) / float(max(1, len(xs) - 1))
    sd = math.sqrt(var)
    if sd <= 1e-12:
        return 0.0
    return float(mu / sd) * float(math.sqrt(float(ann_factor)))


def _moment_stats(xs: list[float]) -> dict:
    ys = [float(x) for x in xs if x is not None and math.isfinite(float(x))]
    n = int(len(ys))
    if n < 3:
        return {"n": n, "mean": None, "std": None, "skew": None, "kurtosis": None, "autocorr1": None}
    mu = float(sum(ys)) / float(n)
    var = float(sum((x - mu) ** 2 for x in ys)) / float(max(1, n - 1))
    sd = float(math.sqrt(max(0.0, var)))
    if sd <= 1e-12:
        return {"n": n, "mean": mu, "std": 0.0, "skew": None, "kurtosis": None, "autocorr1": None}
    m3 = float(sum((x - mu) ** 3 for x in ys)) / float(n)
    m4 = float(sum((x - mu) ** 4 for x in ys)) / float(n)
    skew = float(m3 / (sd**3)) if sd > 0 else None
    kurt = float(m4 / (sd**4)) if sd > 0 else None
    ac1 = None
    if n >= 5:
        x0 = ys[:-1]
        x1 = ys[1:]
        m0 = float(sum(x0)) / float(len(x0))
        m1 = float(sum(x1)) / float(len(x1))
        num = float(sum((a - m0) * (b - m1) for a, b in zip(x0, x1)))
        den = float(sum((a - m0) ** 2 for a in x0))
        if den > 1e-12:
            ac1 = float(num / den)
    return {"n": n, "mean": mu, "std": sd, "skew": skew, "kurtosis": kurt, "autocorr1": ac1}


def _score_row(row: dict, score_cfg: dict, *, universe_size: int | None = None, symbols_covered: int | None = None) -> float:
    if not isinstance(score_cfg, dict) or not score_cfg:
        return 0.0
    mode = str(score_cfg.get("mode", "") or "").strip().lower()
    if mode not in {"project_v1", "project-v1", "project_v2", "project-v2"}:
        return 0.0

    w = score_cfg.get("weights", {}) if isinstance(score_cfg.get("weights", {}), dict) else {}
    caps = score_cfg.get("caps", {}) if isinstance(score_cfg.get("caps", {}), dict) else {}

    ann_log_ret = _safe_float(row.get("ann_log_return", 0.0), 0.0)
    sharpe = _safe_float(row.get("sharpe", 0.0), 0.0)
    mdd = _safe_float(row.get("max_drawdown", 0.0), 0.0)
    to_py = _safe_float(row.get("turnover_per_year", 0.0), 0.0)
    tr_py = _safe_float(row.get("trades_per_year", 0.0), 0.0)
    ret_std = _safe_float(row.get("ann_log_return_std", 0.0), 0.0)

    ann_cap = float(caps.get("ann_log_return_abs", 1.0) or 1.0)
    if ann_cap > 0:
        ann_log_ret = max(-ann_cap, min(ann_cap, float(ann_log_ret)))

    if mode in {"project_v2", "project-v2"}:
        d_turnover = 0.0
        d_trades = 0.0
        d_std = 0.7
    else:
        d_turnover = 0.02
        d_trades = 0.01
        d_std = 0.5

    score = 0.0
    score += float(w.get("ann_log_return", 1.0) or 0.0) * float(ann_log_ret)
    score += float(w.get("sharpe", 0.2) or 0.0) * float(sharpe)
    score -= float(w.get("max_drawdown", 1.0) or 0.0) * float(max(0.0, mdd))
    score -= float(w.get("turnover_per_year", d_turnover) or 0.0) * float(max(0.0, to_py))
    score -= float(w.get("trades_per_year", d_trades) or 0.0) * float(max(0.0, tr_py))
    score -= float(w.get("ann_log_return_std", d_std) or 0.0) * float(max(0.0, ret_std))

    if universe_size is not None and symbols_covered is not None and int(universe_size) > 0:
        cov = float(int(symbols_covered)) / float(int(universe_size))
        score += float(w.get("coverage", 0.5) or 0.0) * float(cov)
    return float(score)

def _constraints_ok(row: dict, cons_cfg: dict, *, scope: str) -> bool:
    if not isinstance(cons_cfg, dict) or not cons_cfg:
        return True
    mdd_abs = cons_cfg.get("max_drawdown_abs", None)
    if mdd_abs is not None and _safe_float(row.get("max_drawdown", 0.0), 0.0) > float(mdd_abs):
        return False
    min_sharpe = cons_cfg.get("min_sharpe", None)
    if min_sharpe is not None and _safe_float(row.get("sharpe", 0.0), 0.0) < float(min_sharpe):
        return False
    min_ann = cons_cfg.get("min_ann_log_return", None)
    if min_ann is not None and _safe_float(row.get("ann_log_return", 0.0), 0.0) < float(min_ann):
        return False
    max_to = cons_cfg.get("max_turnover_per_year", None)
    if max_to is not None and _safe_float(row.get("turnover_per_year", 0.0), 0.0) > float(max_to):
        return False
    max_tr = cons_cfg.get("max_trades_per_year", None)
    if max_tr is not None and _safe_float(row.get("trades_per_year", 0.0), 0.0) > float(max_tr):
        return False
    if str(scope) == "global":
        max_std = cons_cfg.get("max_ann_log_return_std", None)
        if max_std is not None and _safe_float(row.get("ann_log_return_std", 0.0), 0.0) > float(max_std):
            return False
    return True

@dataclass(frozen=True)
class _Params:
    fast: int
    fast: int
    slow: int
    min_spread_bps: float


def _backtest_short_ema(
    closes: list[float],
    *,
    fast: int,
    slow: int,
    min_spread_bps: float,
    turnover_cost_bps: float,
    bars_per_year: float,
    return_series: bool = False,
) -> dict:
    if len(closes) < max(10, int(slow) + 5):
        return {"ok": False, "error": "insufficient_history"}
    px = [float(x) for x in closes]
    ef = _ema_series(px, int(fast))
    es = _ema_series(px, int(slow))
    pos = 0.0
    rets: list[float] = []
    equity: list[float] = [1.0]
    trades = 0
    turnover = 0.0
    cost = float(turnover_cost_bps) / 10000.0
    for i in range(1, len(px)):
        p0 = float(px[i - 1])
        p1 = float(px[i])
        if p0 <= 0 or p1 <= 0:
            r = 0.0
        else:
            r = math.log(p1 / p0)
        spread_bps = ((float(es[i]) - float(ef[i])) / float(p1)) * 10000.0 if p1 > 0 else 0.0
        want_short = (float(ef[i]) < float(es[i])) and (float(spread_bps) >= float(min_spread_bps))
        new_pos = -1.0 if want_short else 0.0
        if new_pos != pos:
            turnover += abs(float(new_pos) - float(pos))
            trades += 1
        net = (-float(pos)) * float(r) - (cost * abs(float(new_pos) - float(pos)))
        rets.append(float(net))
        equity.append(float(equity[-1]) * float(math.exp(net)))
        pos = float(new_pos)
    total_ret = float(equity[-1] - 1.0) if equity else 0.0
    total_log_ret = float(math.log(float(equity[-1]))) if equity and float(equity[-1]) > 0 else float("-inf")
    mdd = _max_drawdown(equity)
    sh = _sharpe(rets, ann_factor=float(bars_per_year))
    years = float(len(rets)) / float(bars_per_year) if float(bars_per_year) > 0 else 0.0
    ann_log_ret = float(total_log_ret) / float(years) if years > 0 and math.isfinite(float(total_log_ret)) else 0.0
    turnover_py = float(turnover) / float(years) if years > 0 else 0.0
    trades_py = float(trades) / float(years) if years > 0 else 0.0
    out = {
        "ok": True,
        "total_return": float(total_ret),
        "total_log_return": float(total_log_ret) if math.isfinite(float(total_log_ret)) else None,
        "ann_log_return": float(ann_log_ret),
        "max_drawdown": float(mdd),
        "sharpe": float(sh),
        "trades": int(trades),
        "trades_per_year": float(trades_py),
        "turnover": float(turnover),
        "turnover_per_year": float(turnover_py),
        "bars": int(len(rets)),
    }
    if bool(return_series):
        out["returns"] = list(rets)
    return out


def _load_symbols_from_csv(path: Path) -> list[str]:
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


def build_report(output_dir: str, cfg_path: str, *, whitelist_csv: str = "", symbols: list[str] | None = None) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    data_cfg = cfg.get("data", {}) if isinstance(cfg.get("data", {}), dict) else {}
    days = int(data_cfg.get("days", 365) or 365)
    interval = str(data_cfg.get("interval", "1h") or "1h")

    cost_cfg = cfg.get("cost", {}) if isinstance(cfg.get("cost", {}), dict) else {}
    turnover_cost_bps, turnover_cost_meta = _effective_turnover_cost_bps(out_root, cost_cfg)

    grid_cfg = cfg.get("grid", {}) if isinstance(cfg.get("grid", {}), dict) else {}
    fast_ws = [int(x) for x in (grid_cfg.get("fast_windows", [24]) or []) if int(x) > 0]
    slow_ws = [int(x) for x in (grid_cfg.get("slow_windows", [72]) or []) if int(x) > 0]
    spread_ws = [float(x) for x in (grid_cfg.get("min_spread_bps_for_entry", [0.0]) or [])]

    cons_cfg = cfg.get("constraints", {}) if isinstance(cfg.get("constraints", {}), dict) else {}
    min_trades = int(cons_cfg.get("min_trades", 5) or 5)
    max_dd_abs = cons_cfg.get("max_drawdown_abs", None)

    rep_cfg = cfg.get("report", {}) if isinstance(cfg.get("report", {}), dict) else {}
    topk_params = int(rep_cfg.get("topk_params", 5) or 5)
    topk_per_symbol = int(rep_cfg.get("topk_per_symbol", 3) or 3)
    score_cfg = cfg.get("score", {}) if isinstance(cfg.get("score", {}), dict) else {}
    global_min_symbols = int(cons_cfg.get("min_symbols_global", 1) or 1)
    trials_cfg = cfg.get("trials_export", {}) if isinstance(cfg.get("trials_export", {}), dict) else {}
    trials_enabled = bool(trials_cfg.get("enabled", False))
    trials_max_global = int(trials_cfg.get("max_global_trials", 5) or 5)
    trials_max_symbols = int(trials_cfg.get("max_symbols", 30) or 30)
    trials_min_bars = int(trials_cfg.get("min_bars", 800) or 800)
    trials_store_returns = bool(trials_cfg.get("store_returns", False))
    trials_returns_tail = int(trials_cfg.get("returns_tail_bars", 3000) or 3000)
    trials_dir_name = str(trials_cfg.get("dir", "strategy_trials") or "strategy_trials").strip() or "strategy_trials"

    wl = str(whitelist_csv or "").strip()
    if symbols is not None:
        syms = [str(s).strip() for s in symbols if str(s).strip()]
    elif wl and Path(wl).exists():
        syms = _load_symbols_from_csv(Path(wl).resolve())
    else:
        syms = []
    if not syms:
        raise SystemExit("No symbols")

    bars_per_year = 24.0 * 365.0 if str(interval).lower().endswith("h") else 365.0
    feed = BinanceDataFeed()
    per_symbol: list[dict] = []
    global_rows: list[dict] = []
    trial_symbols = set(syms[: max(1, int(trials_max_symbols))]) if trials_enabled else set()
    closes_cache: dict[str, list[float]] = {}
    for sym in syms:
        hist = feed.fetch_history_sdk(str(sym), days=int(days), interval=str(interval))
        closes = [float(md.perp_close or 0.0) if float(md.perp_close or 0.0) > 0 else float(md.perp_price or 0.0) for md in (hist or [])]
        if len(closes) < 50:
            per_symbol.append({"symbol": str(sym), "ok": False, "error": "no_history"})
            continue
        if trials_enabled and sym in trial_symbols:
            closes_cache[str(sym)] = list(closes)
        candidates: list[dict] = []
        for f in fast_ws:
            for s in slow_ws:
                if int(f) >= int(s):
                    continue
                for sp in spread_ws:
                    res = _backtest_short_ema(
                        closes,
                        fast=int(f),
                        slow=int(s),
                        min_spread_bps=float(sp),
                        turnover_cost_bps=float(turnover_cost_bps),
                        bars_per_year=float(bars_per_year),
                    )
                    if not bool(res.get("ok", False)):
                        continue
                    if int(res.get("trades", 0) or 0) < int(min_trades):
                        continue
                    row = {**res, "fast": int(f), "slow": int(s), "min_spread_bps": float(sp)}
                    if not _constraints_ok(row, cons_cfg, scope="per_symbol"):
                        continue
                    if score_cfg:
                        row["score"] = _score_row(row, score_cfg)
                    candidates.append(row)
        if score_cfg:
            candidates.sort(
                key=lambda x: (float(x.get("score", 0.0) or 0.0), float(x.get("sharpe", 0.0) or 0.0), float(x.get("total_return", 0.0) or 0.0)),
                reverse=True,
            )
        else:
            candidates.sort(key=lambda x: (float(x.get("sharpe", 0.0) or 0.0), float(x.get("total_return", 0.0) or 0.0)), reverse=True)
        best = candidates[0] if candidates else None
        per_symbol.append(
            {
                "symbol": str(sym),
                "ok": bool(best is not None),
                "best": best,
                "top": candidates[: max(1, int(topk_per_symbol))],
                "candidates": int(len(candidates)),
            }
        )
        for c in candidates[: max(1, int(topk_params))]:
            global_rows.append({**c, "symbol": str(sym)})

    global_rank: dict[str, dict] = {}
    for r in global_rows:
        key = f"f{int(r.get('fast'))}_s{int(r.get('slow'))}_sp{float(r.get('min_spread_bps')):.3f}"
        cur = global_rank.get(key)
        if cur is None:
            global_rank[key] = {
                "fast": int(r.get("fast")),
                "slow": int(r.get("slow")),
                "min_spread_bps": float(r.get("min_spread_bps")),
                "symbols": 0,
                "sharpe_sum": 0.0,
                "ret_sum": 0.0,
                "ann_log_ret_sum": 0.0,
                "ann_log_ret_sq_sum": 0.0,
                "dd_sum": 0.0,
                "turnover_py_sum": 0.0,
                "trades_py_sum": 0.0,
            }
            cur = global_rank[key]
        cur["symbols"] = int(cur.get("symbols", 0) or 0) + 1
        cur["sharpe_sum"] = float(cur.get("sharpe_sum", 0.0) or 0.0) + float(r.get("sharpe", 0.0) or 0.0)
        cur["ret_sum"] = float(cur.get("ret_sum", 0.0) or 0.0) + float(r.get("total_return", 0.0) or 0.0)
        alr = float(r.get("ann_log_return", 0.0) or 0.0)
        cur["ann_log_ret_sum"] = float(cur.get("ann_log_ret_sum", 0.0) or 0.0) + float(alr)
        cur["ann_log_ret_sq_sum"] = float(cur.get("ann_log_ret_sq_sum", 0.0) or 0.0) + float(alr) ** 2
        cur["dd_sum"] = float(cur.get("dd_sum", 0.0) or 0.0) + float(r.get("max_drawdown", 0.0) or 0.0)
        cur["turnover_py_sum"] = float(cur.get("turnover_py_sum", 0.0) or 0.0) + float(r.get("turnover_per_year", 0.0) or 0.0)
        cur["trades_py_sum"] = float(cur.get("trades_py_sum", 0.0) or 0.0) + float(r.get("trades_per_year", 0.0) or 0.0)

    global_list = list(global_rank.values())
    for r in global_list:
        n = max(1, int(r.get("symbols", 0) or 0))
        r["sharpe_avg"] = float(r.get("sharpe_sum", 0.0) or 0.0) / float(n)
        r["total_return_avg"] = float(r.get("ret_sum", 0.0) or 0.0) / float(n)
        r["ann_log_return"] = float(r.get("ann_log_ret_sum", 0.0) or 0.0) / float(n)
        r["max_drawdown"] = float(r.get("dd_sum", 0.0) or 0.0) / float(n)
        r["turnover_per_year"] = float(r.get("turnover_py_sum", 0.0) or 0.0) / float(n)
        r["trades_per_year"] = float(r.get("trades_py_sum", 0.0) or 0.0) / float(n)
        mu = float(r.get("ann_log_return", 0.0) or 0.0)
        sq = float(r.get("ann_log_ret_sq_sum", 0.0) or 0.0) / float(n)
        var = max(0.0, float(sq) - float(mu) ** 2)
        r["ann_log_return_std"] = float(math.sqrt(var))
        if score_cfg and int(r.get("symbols", 0) or 0) >= int(global_min_symbols):
            r["score"] = _score_row(r, score_cfg, universe_size=len(syms), symbols_covered=int(r.get("symbols", 0) or 0))
        elif score_cfg:
            r["score"] = float("-inf")
    global_list = [r for r in global_list if _constraints_ok(r, cons_cfg, scope="global")]
    if score_cfg:
        global_list.sort(
            key=lambda x: (float(x.get("score", float("-inf"))), float(x.get("sharpe_avg", 0.0) or 0.0), float(x.get("total_return_avg", 0.0) or 0.0)),
            reverse=True,
        )
    else:
        global_list.sort(key=lambda x: (float(x.get("sharpe_avg", 0.0) or 0.0), float(x.get("total_return_avg", 0.0) or 0.0)), reverse=True)

    trials_refs = None
    if trials_enabled and closes_cache and global_list:
        top_trials = global_list[: max(1, min(int(trials_max_global), int(len(global_list))))]
        symbols_used = sorted(list(closes_cache.keys()))
        trials: list[dict] = []
        for it in top_trials:
            fast = int(it.get("fast", 0) or 0)
            slow = int(it.get("slow", 0) or 0)
            sp = float(it.get("min_spread_bps", 0.0) or 0.0)
            per_sym_rets: list[list[float]] = []
            for sym in symbols_used:
                closes = closes_cache.get(sym) or []
                if len(closes) < int(trials_min_bars):
                    continue
                res = _backtest_short_ema(
                    closes,
                    fast=int(fast),
                    slow=int(slow),
                    min_spread_bps=float(sp),
                    turnover_cost_bps=float(turnover_cost_bps),
                    bars_per_year=float(bars_per_year),
                    return_series=True,
                )
                rs = res.get("returns", []) if isinstance(res.get("returns", []), list) else []
                rs = [float(x) for x in rs if x is not None and math.isfinite(float(x))]
                if len(rs) >= int(trials_min_bars):
                    per_sym_rets.append(rs)
            if not per_sym_rets:
                continue
            min_len = min(len(x) for x in per_sym_rets)
            if min_len < int(trials_min_bars):
                continue
            port = []
            for j in range(min_len):
                port.append(float(sum(x[j] for x in per_sym_rets)) / float(len(per_sym_rets)))
            ms = _moment_stats(port)
            sr = 0.0
            if ms.get("std") is not None and float(ms.get("std") or 0.0) > 1e-12:
                sr = float(ms.get("mean", 0.0) or 0.0) / float(ms.get("std")) * float(math.sqrt(float(bars_per_year)))
            port_tail = None
            if trials_store_returns:
                tail_n = int(max(200, min(int(trials_returns_tail), int(len(port)))))
                port_tail = [float(round(x, 10)) for x in port[-tail_n:]]
            trials.append(
                {
                    "key": f"f{int(fast)}_s{int(slow)}_sp{float(sp):.3f}",
                    "params": {"fast": int(fast), "slow": int(slow), "min_spread_bps": float(sp)},
                    "symbols_used": int(len(per_sym_rets)),
                    "bars": int(ms.get("n", 0) or 0),
                    "moments": ms,
                    "sharpe": float(sr),
                    "returns_tail": port_tail,
                }
            )
        if trials:
            tdir = out_root / str(trials_dir_name)
            tdir.mkdir(parents=True, exist_ok=True)
            out_trials = {
                "ts_ms": _now_ms(),
                "output_dir": out_root.as_posix(),
                "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
                "universe": {"symbols": int(len(syms)), "days": int(days), "interval": str(interval)},
                "symbols_used": symbols_used,
                "bars_per_year": float(bars_per_year),
                "turnover_cost_bps_effective": float(turnover_cost_bps),
                "returns_tail_bars": (int(trials_returns_tail) if trials_store_returns else None),
                "trials": trials,
            }
            p_trials = tdir / "strategy_trials_report.json"
            p_trials.write_text(json.dumps(out_trials, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            p_manifest = tdir / "strategy_trials_manifest.jsonl"
            with p_manifest.open("w", encoding="utf-8") as f:
                for tr in trials:
                    f.write(json.dumps({"ts_ms": out_trials["ts_ms"], **tr}, ensure_ascii=False) + "\n")
            trials_refs = {"strategy_trials_report": p_trials.as_posix(), "strategy_trials_manifest": p_manifest.as_posix()}

    return {
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "universe": {"symbols": int(len(syms)), "days": int(days), "interval": str(interval)},
        "assumptions": {"turnover_cost_bps_effective": float(turnover_cost_bps), "turnover_cost": turnover_cost_meta},
        "grid": {"fast_windows": fast_ws, "slow_windows": slow_ws, "min_spread_bps_for_entry": spread_ws},
        "trials_export": {
            "enabled": bool(trials_enabled),
            "max_global_trials": int(trials_max_global),
            "max_symbols": int(trials_max_symbols),
            "min_bars": int(trials_min_bars),
            "store_returns": bool(trials_store_returns),
            "returns_tail_bars": (int(trials_returns_tail) if trials_store_returns else None),
            "dir": trials_dir_name,
            "refs": trials_refs,
        },
        "constraints": {
            "min_trades": int(min_trades),
            "max_drawdown_abs": max_dd_abs,
            "min_symbols_global": int(global_min_symbols),
            "min_sharpe": cons_cfg.get("min_sharpe", None),
            "min_ann_log_return": cons_cfg.get("min_ann_log_return", None),
            "max_turnover_per_year": cons_cfg.get("max_turnover_per_year", None),
            "max_trades_per_year": cons_cfg.get("max_trades_per_year", None),
            "max_ann_log_return_std": cons_cfg.get("max_ann_log_return_std", None),
        },
        "score": score_cfg,
        "per_symbol": per_symbol,
        "global_top": global_list[: max(1, int(topk_params))],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/strategy_screening_policy.json")
    ap.add_argument("--whitelist-csv", default="configs/whitelists/universe_active.csv")
    args = ap.parse_args()

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out, str(args.cfg), whitelist_csv=str(args.whitelist_csv))
    p = Path(out) / "strategy_screening_report.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        jl = Path(out) / "strategy_screening_events.jsonl"
        with jl.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rep, ensure_ascii=False) + "\n")
    except Exception:
        pass
    print(f"WROTE {p.as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
