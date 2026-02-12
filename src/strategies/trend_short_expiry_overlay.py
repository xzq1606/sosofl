from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from src.core.models import MarketData, Position, TargetPosition
from src.features.options_expiry import OptionsExpiryFeatureComputer
from src.signals.options_expiry_overlay import OptionsExpiryOverlayConfig, OptionsExpiryRiskOverlay
from src.strategies.base import BaseStrategy
from src.strategies.trend_short import TrendShortConfig, TrendShortStrategy


@dataclass(frozen=True)
class TrendShortExpiryOverlayConfig:
    base: TrendShortConfig
    calendar_path: str = "configs/options_expiry_calendar.json"
    expiry_window_hours: float = 48.0
    overlay: OptionsExpiryOverlayConfig = OptionsExpiryOverlayConfig()


class TrendShortExpiryOverlayStrategy(BaseStrategy):
    def __init__(self, cfg: TrendShortExpiryOverlayConfig):
        self.cfg = cfg
        self._base = TrendShortStrategy(cfg.base)
        self._expiry = OptionsExpiryFeatureComputer(cfg.calendar_path, window_hours=float(cfg.expiry_window_hours))
        self._overlay = OptionsExpiryRiskOverlay(cfg.overlay)
        self._prev_close: float | None = None
        self._fund_buf: list[float] = []

    def _abs_return_1h(self, px: float) -> float:
        if self._prev_close is None or self._prev_close <= 0 or px <= 0:
            self._prev_close = float(px)
            return 0.0
        ar = abs((float(px) / float(self._prev_close)) - 1.0)
        self._prev_close = float(px)
        return float(ar)

    def _range_1h(self, hi: float, lo: float, close: float) -> float:
        c = float(close or 0.0)
        h = float(hi or 0.0)
        l = float(lo or 0.0)
        if c <= 0 or h <= 0 or l <= 0:
            return 0.0
        return max(0.0, float(h - l) / float(c))

    def _funding_z(self, funding_rate: float, window: int = 48) -> float:
        x = float(funding_rate or 0.0)
        self._fund_buf.append(x)
        if len(self._fund_buf) > max(2, int(window)):
            self._fund_buf = self._fund_buf[-int(window) :]
        xs = self._fund_buf
        if len(xs) < 5:
            return 0.0
        mean = sum(xs) / float(len(xs))
        var = sum((v - mean) ** 2 for v in xs) / float(len(xs) - 1)
        std = var**0.5
        if std <= 1e-12:
            return 0.0
        return (x - mean) / std

    def on_market_data(self, data: MarketData, current_positions: Dict[str, Position]) -> Optional[TargetPosition]:
        target = self._base.on_market_data(data, current_positions)
        px = float(data.perp_close or 0.0) if float(data.perp_close or 0.0) > 0 else float(data.perp_price or 0.0)
        absret = self._abs_return_1h(float(px))
        hi = float(data.perp_high or 0.0) if float(data.perp_high or 0.0) > 0 else float(px)
        lo = float(data.perp_low or 0.0) if float(data.perp_low or 0.0) > 0 else float(px)
        rng = self._range_1h(hi, lo, float(px))
        fz = self._funding_z(float(data.funding_rate or 0.0))

        if target is None:
            return None
        if abs(float(target.target_spot_qty)) <= 0 and abs(float(target.target_perp_qty)) <= 0:
            return target

        feat = self._expiry.update(str(data.symbol), int(data.timestamp))
        dec = self._overlay.update(int(data.timestamp), str(data.symbol), {"expiry": feat, "abs_return_1h": absret, "range_1h": rng, "funding_z": fz})
        meta = dec.meta if isinstance(dec.meta, dict) else {}
        if not bool(dec.want_position):
            return target

        try:
            mn = float(meta.get("max_notional_multiplier", 1.0) or 1.0)
        except Exception:
            mn = 1.0
        try:
            lv = float(meta.get("leverage_multiplier", 1.0) or 1.0)
        except Exception:
            lv = 1.0
        m = max(0.0, min(2.0, float(mn), float(lv)))
        if abs(float(m) - 1.0) <= 1e-12:
            return target
        return TargetPosition(symbol=target.symbol, target_spot_qty=float(target.target_spot_qty) * m, target_perp_qty=float(target.target_perp_qty) * m)
