from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Dict, Optional

from src.core.models import MarketData, Position, TargetPosition


class BaseStrategy(ABC):
    @abstractmethod
    def on_market_data(self, data: MarketData, current_positions: Dict[str, Position]) -> Optional[TargetPosition]:
        raise NotImplementedError

