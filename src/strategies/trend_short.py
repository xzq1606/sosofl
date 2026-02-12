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
    adx_window: int = 14
    min_adx: float = 0.0
    max_capital: float = 10000.0
    leverage: float = 1.0
    min_hold_hours: int = 8
    max_funding_pay_rate: float = 0.00005
    trade_only_on_funding_time: bool = False
    hysteresis_bps: float = 0.0


class TrendShortStrategy(BaseStrategy):
    def __init__(self, cfg: TrendShortConfig):
        self.cfg = cfg
        self._ema_fast: float | None = None
        self._ema_slow: float | None = None
        self._alpha_fast = 2.0 / (float(cfg.fast_window) + 1.0)
        self._alpha_slow = 2.0 / (float(cfg.slow_window) + 1.0)
        self._last_state: str = "FLAT"
        self._last_state_change_ts_ms: int | None = None
        self._prev_high: float | None = None
        self._prev_low: float | None = None
        self._prev_close: float | None = None
        self._adx: float | None = None
        self._tr_smooth: float | None = None
        self._pdm_smooth: float | None = None
        self._mdm_smooth: float | None = None
        self._dx_sum: float = 0.0
        self._dm_init_n: int = 0
        self._adx_init_n: int = 0

    def _update_adx(self, high: float, low: float, close: float) -> None:
        n = max(1, int(self.cfg.adx_window))
        if self._prev_high is None or self._prev_low is None or self._prev_close is None:
            self._prev_high = float(high)
            self._prev_low = float(low)
            self._prev_close = float(close)
            return

        up_move = float(high) - float(self._prev_high)
        down_move = float(self._prev_low) - float(low)
        plus_dm = float(up_move) if (up_move > down_move and up_move > 0) else 0.0
        minus_dm = float(down_move) if (down_move > up_move and down_move > 0) else 0.0

        tr = max(
            float(high) - float(low),
            abs(float(high) - float(self._prev_close)),
            abs(float(low) - float(self._prev_close)),
        )

        if self._tr_smooth is None or self._pdm_smooth is None or self._mdm_smooth is None:
            self._dm_init_n += 1
            self._tr_smooth = float(self._tr_smooth or 0.0) + float(tr)
            self._pdm_smooth = float(self._pdm_smooth or 0.0) + float(plus_dm)
            self._mdm_smooth = float(self._mdm_smooth or 0.0) + float(minus_dm)
            if self._dm_init_n < n:
                self._prev_high = float(high)
                self._prev_low = float(low)
                self._prev_close = float(close)
                return
        else:
            self._tr_smooth = float(self._tr_smooth) - (float(self._tr_smooth) / float(n)) + float(tr)
            self._pdm_smooth = float(self._pdm_smooth) - (float(self._pdm_smooth) / float(n)) + float(plus_dm)
            self._mdm_smooth = float(self._mdm_smooth) - (float(self._mdm_smooth) / float(n)) + float(minus_dm)

        tr_s = float(self._tr_smooth or 0.0)
        pdi = (100.0 * float(self._pdm_smooth or 0.0) / tr_s) if tr_s > 0 else 0.0
        mdi = (100.0 * float(self._mdm_smooth or 0.0) / tr_s) if tr_s > 0 else 0.0
        denom = float(pdi + mdi)
        dx = (100.0 * abs(float(pdi - mdi)) / denom) if denom > 0 else 0.0

        if self._adx is None:
            self._adx_init_n += 1
            self._dx_sum += float(dx)
            if self._adx_init_n >= n:
                self._adx = float(self._dx_sum) / float(n)
        else:
            self._adx = ((float(self._adx) * float(n - 1)) + float(dx)) / float(n)

        self._prev_high = float(high)
        self._prev_low = float(low)
        self._prev_close = float(close)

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
        px = float(data.perp_close or 0.0) if float(data.perp_close or 0.0) > 0 else float(data.perp_price)
        self._update_ema(px)
        hi = float(data.perp_high or 0.0) if float(data.perp_high or 0.0) > 0 else px
        lo = float(data.perp_low or 0.0) if float(data.perp_low or 0.0) > 0 else px
        self._update_adx(hi, lo, px)
        if self._ema_fast is None or self._ema_slow is None:
            return None
        ts_ms = int(data.timestamp)
        spot_qty = 0.0
        perp_qty = 0.0
        for p in (current_positions or {}).values():
            if not isinstance(p, Position):
                continue
            if str(p.symbol) != str(data.symbol):
                continue
            if p.instrument_type == InstrumentType.SPOT:
                spot_qty += float(p.qty)
            elif p.instrument_type == InstrumentType.PERP:
                perp_qty += float(p.qty)

        in_hedge = (spot_qty > 0) and (perp_qty < 0)
        max_pay = float(self.cfg.max_funding_pay_rate)
        funding_rate = float(data.funding_rate or 0.0)
        eps = abs(float(self.cfg.hysteresis_bps or 0.0)) / 10000.0
        fast = float(self._ema_fast)
        slow = float(self._ema_slow)
        enter_hedge = fast < (slow * (1.0 - eps))
        exit_hedge = fast > (slow * (1.0 + eps))
        want_hedge = enter_hedge if self._last_state == "FLAT" else (not exit_hedge)
        risk_exit = bool(want_hedge and max_pay > 0 and funding_rate < -abs(max_pay))
        desired_state = "HEDGE" if (want_hedge and not risk_exit) else "FLAT"
        min_adx = float(self.cfg.min_adx or 0.0)
        if desired_state == "HEDGE" and self._last_state == "FLAT" and min_adx > 0:
            if self._adx is None or float(self._adx) < float(min_adx):
                desired_state = "FLAT"

        state_changed = desired_state != self._last_state
        if state_changed:
            if bool(self.cfg.trade_only_on_funding_time):
                funding_cycle_ms = 8 * 3600 * 1000
                if funding_cycle_ms > 0 and (ts_ms % funding_cycle_ms) != 0:
                    return None
            min_hold_ms = int(float(self.cfg.min_hold_hours) * 3600 * 1000)
            if not risk_exit and self._last_state_change_ts_ms is not None and min_hold_ms > 0:
                if (ts_ms - int(self._last_state_change_ts_ms)) < min_hold_ms:
                    return None

        if desired_state == "FLAT":
            if abs(spot_qty) < 1e-9 and abs(perp_qty) < 1e-9:
                return None
            if state_changed:
                self._last_state = "FLAT"
                self._last_state_change_ts_ms = ts_ms
            return TargetPosition(symbol=data.symbol, target_spot_qty=0.0, target_perp_qty=0.0)

        if in_hedge:
            qty = min(abs(float(spot_qty)), abs(float(perp_qty)))
        else:
            notional = float(self.cfg.max_capital) * float(self.cfg.leverage)
            qty = (notional / float(data.perp_price)) if float(data.perp_price) > 0 else 0.0
        qty = float(qty)

        if state_changed:
            self._last_state = "HEDGE"
            self._last_state_change_ts_ms = ts_ms
        return TargetPosition(symbol=data.symbol, target_spot_qty=qty, target_perp_qty=-qty)
