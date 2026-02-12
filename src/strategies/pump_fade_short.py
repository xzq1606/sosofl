from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from src.core.models import Position, TargetPosition, MarketData
from src.strategies.base import BaseStrategy
from tools.pump_fade_score import compute_pump_fade_score


@dataclass
class PumpFadeShortConfig:
    symbol: str
    pump_lookback: int = 12
    pump_return_threshold: float = 0.12
    fade_drawdown_threshold: float = 0.12
    max_drawdown_from_peak_high: float = 0.16
    recency_bars: int = 24
    score_threshold: float = 60.0
    hold_bars: int = 12
    max_capital: float = 10000.0
    leverage: float = 1.0
    cooldown_bars: int = 12
    stop_loss_pct: float = 0.02
    min_funding_rate: float = 0.0
    min_consecutive_down_closes: int = 3


class PumpFadeShortStrategy(BaseStrategy):
    def __init__(self, cfg: PumpFadeShortConfig):
        self.cfg = cfg
        self._closes: list[float] = []
        self._highs: list[float] = []
        self._bar_i: int = -1
        self._entry_i: int | None = None
        self._entry_px: float | None = None
        self._last_exit_i: int | None = None

    def on_market_data(self, data: MarketData, current_positions: Dict[str, Position]) -> Optional[TargetPosition]:
        self._bar_i += 1
        self._closes.append(float(data.perp_close or data.perp_price))
        self._highs.append(float(data.perp_high or data.perp_price))
        if len(self._closes) > 5000:
            self._closes = self._closes[-4000:]
            self._highs = self._highs[-4000:]

        key = f"{self.cfg.symbol}_PERP"
        pos = current_positions.get(key)
        cur_qty = float(pos.qty) if pos else 0.0

        if abs(cur_qty) > 1e-9:
            entry_px = self._entry_px
            px = float(data.perp_price)
            if (
                entry_px is not None
                and entry_px > 0
                and px > 0
                and float(data.perp_high or px) >= float(entry_px) * (1.0 + float(self.cfg.stop_loss_pct))
            ):
                self._entry_i = None
                self._entry_px = None
                self._last_exit_i = int(self._bar_i)
                return TargetPosition(symbol=self.cfg.symbol, target_spot_qty=0.0, target_perp_qty=0.0)
            hold = max(1, int(self.cfg.hold_bars))
            if self._entry_i is not None and int(self._bar_i) >= int(self._entry_i) + hold - 1:
                self._entry_i = None
                self._entry_px = None
                self._last_exit_i = int(self._bar_i)
                return TargetPosition(symbol=self.cfg.symbol, target_spot_qty=0.0, target_perp_qty=0.0)
            return None

        if self._last_exit_i is not None and int(self._bar_i) - int(self._last_exit_i) < int(self.cfg.cooldown_bars):
            return None

        r = compute_pump_fade_score(
            self._closes,
            self._highs,
            pump_lookback=int(self.cfg.pump_lookback),
            pump_return_threshold=float(self.cfg.pump_return_threshold),
            fade_drawdown_threshold=float(self.cfg.fade_drawdown_threshold),
            recency_bars=int(self.cfg.recency_bars),
        )
        if not bool(r.get("ok")):
            return None
        if float(r.get("score", 0.0) or 0.0) < float(self.cfg.score_threshold):
            return None
        if float(data.funding_rate or 0.0) < float(self.cfg.min_funding_rate):
            return None
        dd = float(r.get("drawdown_from_peak_high", 0.0) or 0.0)
        if float(self.cfg.max_drawdown_from_peak_high) > 0 and dd > float(self.cfg.max_drawdown_from_peak_high):
            return None
        k = int(self.cfg.min_consecutive_down_closes)
        if k > 0 and len(self._closes) >= k + 1:
            for i in range(1, k + 1):
                if float(self._closes[-i]) >= float(self._closes[-i - 1]):
                    return None

        px = float(data.perp_price)
        if px <= 0:
            return None
        notional = float(self.cfg.max_capital) * float(self.cfg.leverage)
        qty = -1.0 * float(notional) / float(px)
        self._entry_i = int(self._bar_i)
        self._entry_px = float(px)
        return TargetPosition(symbol=self.cfg.symbol, target_spot_qty=0.0, target_perp_qty=float(qty))
