from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from src.core.models import MarketData, Position, TargetPosition
from src.features.funding import FundingFeatureComputer
from src.signals.base import SignalProvider
from src.strategies.base import BaseStrategy


@dataclass(frozen=True)
class SignalCarryConfig:
    symbol: str
    target_notional: float = 10000.0
    use_entry_qty: bool = True
    feature_ema_alpha: float = 0.2
    feature_mean_window: int = 24


class SignalCarryStrategy(BaseStrategy):
    def __init__(self, cfg: SignalCarryConfig, signal: SignalProvider):
        self.cfg = cfg
        self.signal = signal
        self._features = FundingFeatureComputer(ema_alpha=float(cfg.feature_ema_alpha), mean_window=int(cfg.feature_mean_window))
        self._held_qty: float = 0.0
        self._in_pos: bool = False

    def on_market_data(self, data: MarketData, current_positions: Dict[str, Position]) -> Optional[TargetPosition]:
        if data.symbol != self.cfg.symbol:
            return None

        px = float(data.perp_price or 0.0)
        if px <= 0:
            return TargetPosition(symbol=data.symbol, target_spot_qty=0.0, target_perp_qty=0.0)

        feats = self._features.update(float(data.funding_rate or 0.0))
        dec = self.signal.update(int(data.timestamp), str(data.symbol), feats)
        want = bool(dec.want_position)

        if want and not self._in_pos:
            qty = float(self.cfg.target_notional) / px if float(self.cfg.target_notional) > 0 else 0.0
            self._held_qty = float(qty)
            self._in_pos = True
        if (not want) and self._in_pos:
            self._held_qty = 0.0
            self._in_pos = False

        if not want:
            return TargetPosition(symbol=data.symbol, target_spot_qty=0.0, target_perp_qty=0.0)

        if not self.cfg.use_entry_qty:
            qty = float(self.cfg.target_notional) / px if float(self.cfg.target_notional) > 0 else 0.0
            self._held_qty = float(qty)

        qty = float(self._held_qty)
        return TargetPosition(symbol=data.symbol, target_spot_qty=qty, target_perp_qty=-qty)
