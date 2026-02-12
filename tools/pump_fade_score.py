from __future__ import annotations

import math


def _clamp(x: float, lo: float, hi: float) -> float:
    return float(max(float(lo), min(float(hi), float(x))))


def _sigmoid(x: float) -> float:
    x = _clamp(float(x), -60.0, 60.0)
    return float(1.0 / (1.0 + math.exp(-x)))


def _safe_div(a: float, b: float) -> float:
    b = float(b)
    if b == 0.0 or not math.isfinite(b):
        return 0.0
    return float(a) / b


def compute_pump_fade_score(
    closes: list[float],
    highs: list[float],
    *,
    pump_lookback: int,
    pump_return_threshold: float,
    fade_drawdown_threshold: float,
    recency_bars: int,
) -> dict:
    n = min(len(closes), len(highs))
    if n <= max(3, int(pump_lookback) + 1):
        return {"score": 0.0, "ok": False}

    lb = max(2, int(pump_lookback))
    rec = max(1, int(recency_bars))
    pump_thr = float(pump_return_threshold)
    fade_thr = float(fade_drawdown_threshold)

    best = None
    for peak_i in range(lb, n):
        if (n - 1) - peak_i > rec:
            continue
        start_i = int(peak_i - lb)
        c0 = float(closes[start_i])
        c1 = float(closes[peak_i])
        if c0 <= 0.0:
            continue
        pump_ret = (c1 / c0) - 1.0
        if not math.isfinite(pump_ret):
            continue
        peak_high = float(max(highs[start_i : peak_i + 1]))
        cur = float(closes[-1])
        if peak_high <= 0.0:
            continue
        dd = (peak_high - cur) / peak_high
        if not math.isfinite(dd):
            continue
        best = {"peak_i": int(peak_i), "pump_ret": float(pump_ret), "peak_high": float(peak_high), "dd": float(dd)}
        break

    if best is None:
        return {"score": 0.0, "ok": False}

    if pump_thr > 0 and float(best["pump_ret"]) < pump_thr:
        return {"score": 0.0, "ok": False}
    if fade_thr > 0 and float(best["dd"]) < fade_thr:
        return {"score": 0.0, "ok": False}

    pump_strength = _safe_div(best["pump_ret"], pump_thr if pump_thr > 0 else 1.0)
    fade_strength = _safe_div(best["dd"], fade_thr if fade_thr > 0 else 1.0)
    pump_s = _sigmoid((pump_strength - 1.0) * 2.0)
    fade_s = _sigmoid((fade_strength - 1.0) * 2.0)

    raw = (0.55 * pump_s) + (0.45 * fade_s)
    score = float(_clamp(raw, 0.0, 1.0) * 100.0)
    return {
        "ok": True,
        "score": score,
        "pump_ret": float(best["pump_ret"]),
        "drawdown_from_peak_high": float(best["dd"]),
        "peak_i": int(best["peak_i"]),
        "peak_high": float(best["peak_high"]),
        "pump_strength": float(pump_strength),
        "fade_strength": float(fade_strength),
        "pump_score": float(pump_s),
        "fade_score": float(fade_s),
    }
