from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import Dict, Optional

from src.core.models import InstrumentType, MarketData, Position, TargetPosition
from src.strategies.base import BaseStrategy


@dataclass(frozen=True)
class TrendDirectionalPerpConfig:
    symbol: str
    fast_window: int = 24
    slow_window: int = 72
    max_capital: float = 10000.0
    leverage: float = 1.0
    min_hold_hours: int = 8
    allow_long: bool = True
    allow_short: bool = True
    ema_spread_min_bps: float = 0.0
    signal_confirm_bars: int = 1
    chop_window_bars: int = 48
    chop_ratio_max: float = 1.0
    vol_window_bars: int = 48
    vol_min_bps: float = 0.0
    trend_z_window_bars: int = 48
    trend_z_min: float = 0.0
    trend_filter_enabled: bool = False
    trend_strength_min_bps: float = 0.0
    trend_price_below_slow_min_bps: float = 0.0
    trend_ma_fast: int = 168
    trend_ma_mid: int = 600
    trend_ma_slow: int = 2376
    trend_confirm_bars: int = 1


class TrendDirectionalPerpStrategy(BaseStrategy):
    def __init__(self, cfg: TrendDirectionalPerpConfig):
        self.cfg = cfg
        self._ema_fast: float | None = None
        self._ema_slow: float | None = None
        self._alpha_fast = 2.0 / (float(cfg.fast_window) + 1.0)
        self._alpha_slow = 2.0 / (float(cfg.slow_window) + 1.0)
        self._last_signal: int = 0
        self._last_state_change_ts_ms: int | None = None
        self._trend_ema_fast: float | None = None
        self._trend_ema_mid: float | None = None
        self._trend_ema_slow: float | None = None
        self._trend_alpha_fast = 2.0 / (float(max(1, int(cfg.trend_ma_fast))) + 1.0)
        self._trend_alpha_mid = 2.0 / (float(max(1, int(cfg.trend_ma_mid))) + 1.0)
        self._trend_alpha_slow = 2.0 / (float(max(1, int(cfg.trend_ma_slow))) + 1.0)
        self._trend_confirm_n: int = 0
        self._trend_strength_bps: float = 0.0
        self._trend_price_below_slow_bps: float = 0.0
        self._signal_confirm_n: int = 0
        self._signal_confirm_sign: int = 0
        self._chop_returns: list[float] = []
        self._prev_px: float | None = None

    def _update_ema(self, price: float):
        if self._ema_fast is None:
            self._ema_fast = float(price)
        else:
            self._ema_fast = (self._alpha_fast * float(price)) + ((1.0 - self._alpha_fast) * self._ema_fast)
        if self._ema_slow is None:
            self._ema_slow = float(price)
        else:
            self._ema_slow = (self._alpha_slow * float(price)) + ((1.0 - self._alpha_slow) * self._ema_slow)

    def _update_trend_ma(self, price: float) -> tuple[float | None, float | None, float | None]:
        px = float(price)
        if self._trend_ema_fast is None:
            self._trend_ema_fast = px
        else:
            a = float(self._trend_alpha_fast)
            self._trend_ema_fast = (a * px) + ((1.0 - a) * float(self._trend_ema_fast))
        if self._trend_ema_mid is None:
            self._trend_ema_mid = px
        else:
            a = float(self._trend_alpha_mid)
            self._trend_ema_mid = (a * px) + ((1.0 - a) * float(self._trend_ema_mid))
        if self._trend_ema_slow is None:
            self._trend_ema_slow = px
        else:
            a = float(self._trend_alpha_slow)
            self._trend_ema_slow = (a * px) + ((1.0 - a) * float(self._trend_ema_slow))

        ma_fast = self._trend_ema_fast
        ma_mid = self._trend_ema_mid
        ma_slow = self._trend_ema_slow
        try:
            denom = float(price) if float(price) > 0 else 0.0
            spread = float(ma_slow) - float(ma_fast)
            self._trend_strength_bps = (spread / denom) * 10000.0 if denom > 0 else 0.0
            self._trend_price_below_slow_bps = ((float(ma_slow) - float(price)) / denom) * 10000.0 if denom > 0 else 0.0
        except Exception:
            self._trend_strength_bps = 0.0
            self._trend_price_below_slow_bps = 0.0
        ok = bool(float(ma_fast) < float(ma_mid) < float(ma_slow))
        if ok:
            self._trend_confirm_n += 1
        else:
            self._trend_confirm_n = 0
        return ma_fast, ma_mid, ma_slow

    def on_market_data(self, data: MarketData, current_positions: Dict[str, Position]) -> Optional[TargetPosition]:
        if data.symbol != self.cfg.symbol:
            return None
        self._update_ema(data.perp_price)
        self._update_trend_ma(data.perp_price)
        if self._ema_fast is None or self._ema_slow is None:
            return None

        ts_ms = int(data.timestamp)
        px = float(data.perp_price)
        prev_px = float(self._prev_px) if self._prev_px is not None else float(px)
        self._prev_px = float(px)
        r = math.log(float(px) / float(prev_px)) if float(px) > 0 and float(prev_px) > 0 else 0.0
        self._chop_returns.append(float(r))
        max_ret_n = max(2, int(self.cfg.chop_window_bars or 48))
        if len(self._chop_returns) > max_ret_n:
            self._chop_returns = self._chop_returns[-max_ret_n:]

        if self._ema_fast > self._ema_slow:
            signal = 1
        elif self._ema_fast < self._ema_slow:
            signal = -1
        else:
            signal = 0
        if signal > 0 and not bool(self.cfg.allow_long):
            signal = 0
        if signal < 0 and not bool(self.cfg.allow_short):
            signal = 0

        if int(signal) != 0 and int(signal) == int(self._signal_confirm_sign):
            self._signal_confirm_n += 1
        elif int(signal) != 0:
            self._signal_confirm_sign = int(signal)
            self._signal_confirm_n = 1
        else:
            self._signal_confirm_sign = 0
            self._signal_confirm_n = 0

        perp_qty = 0.0
        for p in (current_positions or {}).values():
            if not isinstance(p, Position):
                continue
            if str(p.symbol) != str(data.symbol):
                continue
            if p.instrument_type == InstrumentType.PERP:
                perp_qty += float(p.qty)

        current_sign = 0 if abs(perp_qty) < 1e-9 else (1 if perp_qty > 0 else -1)
        if int(current_sign) == 0 and int(signal) != 0:
            need = max(1, int(self.cfg.signal_confirm_bars))
            if int(self._signal_confirm_n) < need:
                signal = 0
            else:
                ratio_max = float(self.cfg.chop_ratio_max or 1.0)
                if ratio_max < 1.0:
                    rets = list(self._chop_returns)
                    signs: list[int] = []
                    for x in rets:
                        if x > 0:
                            signs.append(1)
                        elif x < 0:
                            signs.append(-1)
                        else:
                            signs.append(0)
                    changes = 0
                    prev = 0
                    for s in signs:
                        if s == 0:
                            continue
                        if prev != 0 and s != prev:
                            changes += 1
                        prev = s
                    denom = max(1, len(rets))
                    chop_ratio = float(changes) / float(denom)
                    if chop_ratio > ratio_max:
                        signal = 0
                if int(signal) != 0 and float(self.cfg.vol_min_bps or 0.0) > 0:
                    n = max(2, int(self.cfg.vol_window_bars or 48))
                    rets = list(self._chop_returns[-n:])
                    vol = statistics.pstdev(rets) if len(rets) >= 2 else 0.0
                    vol_bps = float(vol) * 10000.0
                    if vol_bps < float(self.cfg.vol_min_bps):
                        signal = 0
                if int(signal) != 0 and float(self.cfg.trend_z_min or 0.0) > 0:
                    n = max(2, int(self.cfg.trend_z_window_bars or 48))
                    rets = list(self._chop_returns[-n:])
                    mu = statistics.mean(rets) if rets else 0.0
                    sd = statistics.pstdev(rets) if len(rets) >= 2 else 0.0
                    if int(signal) > 0 and float(mu) <= 0:
                        signal = 0
                    elif int(signal) < 0 and float(mu) >= 0:
                        signal = 0
                    else:
                        z = (abs(float(mu)) / float(sd)) * math.sqrt(float(len(rets))) if float(sd) > 0 and len(rets) > 0 else 0.0
                        if float(z) < float(self.cfg.trend_z_min):
                            signal = 0
        if int(current_sign) == 0 and float(self.cfg.ema_spread_min_bps or 0.0) > 0:
            try:
                denom = float(data.perp_price) if float(data.perp_price) > 0 else 0.0
                spread_bps = (abs(float(self._ema_fast) - float(self._ema_slow)) / denom) * 10000.0 if denom > 0 else 0.0
            except Exception:
                spread_bps = 0.0
            if spread_bps < float(self.cfg.ema_spread_min_bps):
                signal = 0
        if signal < 0 and bool(self.cfg.trend_filter_enabled) and int(current_sign) == 0:
            need = max(1, int(self.cfg.trend_confirm_bars))
            min_bps = float(self.cfg.trend_strength_min_bps or 0.0)
            below_slow_min_bps = float(self.cfg.trend_price_below_slow_min_bps or 0.0)
            if int(self._trend_confirm_n) < need:
                signal = 0
            elif float(self._trend_strength_bps) < float(min_bps):
                signal = 0
            elif float(self._trend_price_below_slow_bps) < float(below_slow_min_bps):
                signal = 0
        desired_sign = int(signal)

        if desired_sign != current_sign:
            min_hold_ms = int(float(self.cfg.min_hold_hours) * 3600 * 1000)
            if self._last_state_change_ts_ms is not None and min_hold_ms > 0:
                if (ts_ms - int(self._last_state_change_ts_ms)) < min_hold_ms:
                    return None
            self._last_state_change_ts_ms = ts_ms

        if desired_sign == 0:
            if abs(perp_qty) < 1e-9:
                return None
            return TargetPosition(symbol=data.symbol, target_spot_qty=0.0, target_perp_qty=0.0)

        if current_sign == desired_sign and abs(perp_qty) > 1e-9:
            target_qty = float(perp_qty)
        else:
            notional = float(self.cfg.max_capital) * float(self.cfg.leverage)
            qty = (notional / float(data.perp_price)) if float(data.perp_price) > 0 else 0.0
            target_qty = float(desired_sign) * float(qty)

        self._last_signal = desired_sign
        return TargetPosition(symbol=data.symbol, target_spot_qty=0.0, target_perp_qty=float(target_qty))

