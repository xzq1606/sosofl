from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class FundingFeatures:
    funding_rate: float
    funding_ema: Optional[float]
    funding_mean: Optional[float]


class FundingFeatureComputer:
    def __init__(self, ema_alpha: float = 0.2, mean_window: int = 24, hold_last_nonzero: bool = True):
        self.ema_alpha = float(ema_alpha)
        self.mean_window = int(mean_window)
        self.hold_last_nonzero = bool(hold_last_nonzero)
        self._ema: float | None = None
        self._buf: list[float] = []
        self._last_nonzero: float | None = None

    def update(self, funding_rate: float) -> FundingFeatures:
        raw = float(funding_rate or 0.0)
        if self.hold_last_nonzero and raw == 0.0 and self._last_nonzero is not None:
            fr = float(self._last_nonzero)
        else:
            fr = raw
        if raw != 0.0:
            self._last_nonzero = float(raw)
        if self._ema is None:
            self._ema = fr
        else:
            a = float(self.ema_alpha)
            self._ema = (1.0 - a) * float(self._ema) + a * fr

        self._buf.append(fr)
        if len(self._buf) > max(1, int(self.mean_window)):
            self._buf = self._buf[-int(self.mean_window) :]
        mean = (sum(self._buf) / len(self._buf)) if self._buf else None
        return FundingFeatures(funding_rate=fr, funding_ema=self._ema, funding_mean=mean)
