from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from src.core.models import InstrumentType, MarketData, Position, TargetPosition
from src.strategies.base import BaseStrategy


@dataclass(frozen=True)
class TrendShortConfig:
    symbol: str
    fast_window: int = 24
    slow_window: int = 72
    atr_window: int = 48
    atr_stop_mult: float = 3.0
    max_capital: float = 10000.0
    leverage: float = 1.0
    min_hold_hours: int = 8
    max_funding_pay_rate: float = 0.00005
    trade_only_on_funding_time: bool = False


class TrendShortStrategy(BaseStrategy):
    def __init__(self, cfg: TrendShortConfig):
        self.cfg = cfg
        self._ema_fast: float | None = None
        self._ema_slow: float | None = None
        self._alpha_fast = 2.0 / (float(cfg.fast_window) + 1.0)
        self._alpha_slow = 2.0 / (float(cfg.slow_window) + 1.0)

    def _update_ema(self, price: float):
        if self._ema_fast is None:
            self._ema_fast = float(price)
        else:
            self._ema_fast = (self._alpha_fast * float(price)) + ((1.0 - self._alpha_fast) * self._ema_fast)
        if self._ema_slow is None:
            self._ema_slow = float(price)
        else:
            self._ema_slow = (self._alpha_slow * float(price)) + ((1.0 - self._alpha_slow) * self._ema_slow)

    def on_market_data(self, data: MarketData, current_positions: Dict[str, Position]) -> Optional[TargetPosition]:
        if data.symbol != self.cfg.symbol:
            return None
        self._update_ema(data.perp_price)
        if self._ema_fast is None or self._ema_slow is None:
            return None

        want_short = self._ema_fast < self._ema_slow

        notional = float(self.cfg.max_capital) * float(self.cfg.leverage)
        qty = (notional / float(data.perp_price)) if float(data.perp_price) > 0 else 0.0
        qty = float(qty)

        if want_short:
            return TargetPosition(symbol=data.symbol, target_spot_qty=qty, target_perp_qty=-qty)
        return TargetPosition(symbol=data.symbol, target_spot_qty=0.0, target_perp_qty=0.0)

