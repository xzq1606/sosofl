from __future__ import annotations

import json
import math
from collections import deque
from pathlib import Path


def _safe_float(x: object, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _safe_int(x: object, default: int = 0) -> int:
    try:
        return int(float(x)) if isinstance(x, (int, float)) else int(str(x).strip())
    except Exception:
        return int(default)


def _median(xs: list[float]) -> float | None:
    ys = sorted([float(x) for x in xs if math.isfinite(float(x))])
    if not ys:
        return None
    m = len(ys) // 2
    if len(ys) % 2 == 1:
        return float(ys[m])
    return 0.5 * (float(ys[m - 1]) + float(ys[m]))


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(_read_text(path))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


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


def effective_cost_bps(out_root: Path, cfg: dict) -> tuple[float | None, dict]:
    meta: dict = {"source": None}
    if not isinstance(cfg, dict) or not cfg:
        return None, meta

    which = str(cfg.get("slippage_quantile", "p90") or "p90").strip().lower()
    if which not in {"mean", "p90"}:
        which = "p90"
    meta["slippage_quantile"] = which

    if bool(cfg.get("use_cost_deviation_events", True)):
        lb = int(cfg.get("cost_deviation_lookback", 14) or 14)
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

    if bool(cfg.get("use_cost_deviation_report", True)):
        cd = _read_json(out_root / "cost_deviation_report.json")
        obs = cd.get("observed", {}) if isinstance(cd.get("observed", {}), dict) else {}
        fee_bps = obs.get("fee_bps", None)
        slip_bps = obs.get("adverse_slippage_bps_mean", None) if which == "mean" else obs.get("adverse_slippage_bps_p90", None)
        if fee_bps is not None or slip_bps is not None:
            fee = _safe_float(fee_bps, 0.0) if fee_bps is not None else 0.0
            slip = _safe_float(slip_bps, 0.0) if slip_bps is not None else 0.0
            meta.update({"source": "cost_deviation_report.json", "fee_bps": fee_bps, "slippage_bps": slip_bps})
            return float(fee + slip), meta

    fallback = cfg.get("fallback_cost_bps", None)
    if fallback is not None:
        meta.update({"source": "fallback", "fallback_cost_bps": fallback})
        return float(_safe_float(fallback, 0.0)), meta

    return None, meta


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


def exec_risk_penalty_bps(out_root: Path, cfg: dict) -> tuple[float | None, dict]:
    meta: dict = {"enabled": False}
    if not isinstance(cfg, dict) or not cfg:
        return None, meta
    if not bool(cfg.get("use_exec_quality_daily_penalty", True)):
        return None, meta
    model = cfg.get("exec_quality_penalty", {}) if isinstance(cfg.get("exec_quality_penalty", {}), dict) else {}
    lb = int(cfg.get("exec_quality_lookback", 14) or 14)
    rows = _read_exec_quality_daily_tail(out_root, lb)
    if not rows:
        meta["enabled"] = True
        meta["missing"] = True
        return None, meta

    timeout_med = _median([_safe_float(r.get("timeout_order_rate", 0.0), 0.0) for r in rows])

    def med_rate(num_key: str, den_key: str) -> float | None:
        xs: list[float] = []
        for r in rows:
            den = max(1, int(r.get(den_key, 0) or 0))
            num = int(r.get(num_key, 0) or 0)
            xs.append(float(num) / float(den))
        return _median(xs)

    order_err_med = med_rate("order_error_count", "orders")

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

    total = float(p_timeout + p_err)
    meta.update({"enabled": True, "lookback": int(lb), "penalty_bps": float(total), "details": {"timeout_order_rate": d_timeout, "order_error_rate": d_err}})
    return float(total), meta


def net_score(edge_bps: float, *, multiplier: float, cost_bps: float | None, exec_pen_bps: float | None, cost_weight: float) -> tuple[float, dict]:
    c = float(cost_bps) if cost_bps is not None and math.isfinite(float(cost_bps)) else 0.0
    p = float(exec_pen_bps) if exec_pen_bps is not None and math.isfinite(float(exec_pen_bps)) else 0.0
    raw = float(edge_bps) - (float(cost_weight) * (float(c) + float(p)))
    return float(max(0.0, raw) * float(multiplier)), {"edge_bps": float(edge_bps), "cost_bps": cost_bps, "exec_penalty_bps": exec_pen_bps, "cost_weight": float(cost_weight), "raw_net_edge_bps": float(raw), "multiplier": float(multiplier)}

