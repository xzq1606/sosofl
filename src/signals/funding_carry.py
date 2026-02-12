from __future__ import annotations

from dataclasses import dataclass

from src.features.funding import FundingFeatures
from src.signals.base import SignalDecision, SignalProvider


@dataclass(frozen=True)
class FundingCarrySignalConfig:
    enter_funding_rate: float = 0.0
    exit_funding_rate: float = 0.0
    use_ema: bool = True
    min_hold_hours: int = 24


class FundingCarrySignal(SignalProvider):
    def __init__(self, cfg: FundingCarrySignalConfig):
        self.cfg = cfg
        self._in_pos: bool = False
        self._last_change_ts_ms: int | None = None

    def update(self, ts_ms: int, symbol: str, features: FundingFeatures) -> SignalDecision:
        x = float(features.funding_ema if (self.cfg.use_ema and features.funding_ema is not None) else features.funding_rate)
        enter = float(self.cfg.enter_funding_rate)
        exit_ = float(self.cfg.exit_funding_rate)

        want = self._in_pos
        if not self._in_pos:
            want = x >= enter
        else:
            want = x > exit_

        changed = bool(want != self._in_pos)
        if changed:
            min_hold_ms = max(0, int(self.cfg.min_hold_hours)) * 3600_000
            if self._last_change_ts_ms is not None and min_hold_ms > 0:
                if (int(ts_ms) - int(self._last_change_ts_ms)) < int(min_hold_ms):
                    want = self._in_pos
                    changed = False
        if changed:
            self._in_pos = bool(want)
            self._last_change_ts_ms = int(ts_ms)

        meta = {
            "symbol": str(symbol),
            "x": x,
            "enter": enter,
            "exit": exit_,
            "use_ema": bool(self.cfg.use_ema),
            "funding_rate": float(features.funding_rate),
            "funding_ema": features.funding_ema,
        }
        return SignalDecision(want_position=bool(self._in_pos), strength=1.0, meta=meta)
