from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from src.core.models import MarketData, Position, TargetPosition
from src.strategies.base import BaseStrategy


@dataclass(frozen=True)
class FundingCarryConfig:
    symbol: str
    target_notional: float = 10000.0


class FundingCarryStrategy(BaseStrategy):
    def __init__(self, cfg: FundingCarryConfig):
        self.cfg = cfg

    def on_market_data(self, data: MarketData, current_positions: Dict[str, Position]) -> Optional[TargetPosition]:
        if data.symbol != self.cfg.symbol:
            return None
        px = float(data.perp_price)
        if px <= 0:
            return TargetPosition(symbol=data.symbol, target_spot_qty=0.0, target_perp_qty=0.0)
        qty = float(self.cfg.target_notional) / px
        return TargetPosition(symbol=data.symbol, target_spot_qty=qty, target_perp_qty=-qty)

