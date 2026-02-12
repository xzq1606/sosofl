from __future__ import annotations

import math


def _clamp(x: float, lo: float, hi: float) -> float:
    return float(max(float(lo), min(float(hi), float(x))))


def _sigmoid(x: float) -> float:
    x = _clamp(float(x), -60.0, 60.0)
    return float(1.0 / (1.0 + math.exp(-x)))


def _ema(values: list[float], span: int) -> list[float]:
    span = max(1, int(span))
    alpha = 2.0 / (float(span) + 1.0)
    out: list[float] = []
    prev = None
    for v in values:
        x = float(v)
        prev = x if prev is None else (alpha * x + (1.0 - alpha) * float(prev))
        out.append(float(prev))
    return out


def _atr_pct(highs: list[float], lows: list[float], closes: list[float], window: int = 14) -> float | None:
    n = min(len(highs), len(lows), len(closes))
    if n < max(3, int(window) + 1):
        return None
    trs: list[float] = []
    for i in range(1, n):
        h = float(highs[i])
        l = float(lows[i])
        pc = float(closes[i - 1])
        tr = max(h - l, abs(h - pc), abs(l - pc))
        trs.append(float(tr))
    w = max(2, int(window))
    tail = trs[-w:] if len(trs) >= w else trs
    if not tail:
        return None
    atr = float(sum(tail) / float(len(tail)))
    c = float(closes[-1])
    if c <= 0:
        return None
    return float(atr / c)


def compute_regime_risk_score(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    funding_rates: list[float] | None = None,
    *,
    fast_span: int = 12,
    slow_span: int = 36,
    atr_window: int = 14,
) -> dict:
    n = min(len(closes), len(highs), len(lows))
    if n < max(50, int(slow_span) + 5):
        return {"ok": False, "risk_score": 0.0}

    cls = [float(x) for x in closes[:n]]
    ema_fast = _ema(cls, int(fast_span))
    ema_slow = _ema(cls, int(slow_span))
    c = float(cls[-1])
    ef = float(ema_fast[-1])
    es = float(ema_slow[-1])

    trend_up = 1.0 if (c > es and ef > es) else 0.0
    slope = float(ema_slow[-1] - ema_slow[-5]) / max(1.0, float(abs(ema_slow[-5])))
    slope_up = _sigmoid((slope - 0.001) * 200.0)

    atrp = _atr_pct(highs[:n], lows[:n], cls, window=int(atr_window))
    vol_risk = 0.0
    if atrp is not None and math.isfinite(float(atrp)):
        vol_risk = _sigmoid((float(atrp) - 0.05) * 20.0)

    pay_rate = 0.0
    if funding_rates:
        fr = [float(x) for x in funding_rates if x is not None and math.isfinite(float(x))]
        tail = fr[-30:] if len(fr) > 30 else fr
        if tail:
            pay = [max(0.0, -float(x)) for x in tail]
            pay_rate = float(sum(pay) / float(len(pay)))
    funding_risk = _sigmoid((pay_rate - 0.00005) * 6000.0)

    raw = (0.45 * trend_up) + (0.25 * slope_up) + (0.20 * vol_risk) + (0.10 * funding_risk)
    risk = float(_clamp(raw, 0.0, 1.0) * 100.0)
    return {
        "ok": True,
        "risk_score": risk,
        "trend_up": bool(trend_up > 0),
        "slope": float(slope),
        "atr_pct": float(atrp) if atrp is not None else None,
        "funding_pay_rate": float(pay_rate),
    }

