from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Any, Deque
from collections import deque
import math

from src.core.models import InstrumentType, MarketData, Position, TargetPosition
from src.strategies.base import BaseStrategy


@dataclass(frozen=True)
class TrendShortEnhancedConfig:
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
    enable_rsi_confirm: bool = False
    rsi_window: int = 14
    rsi_oversold: float = 30.0
    rsi_overbought: float = 70.0
    enable_macd_confirm: bool = False
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    enable_volatility_adaptive: bool = False
    volatility_window: int = 20
    high_volatility_threshold: float = 0.03
    low_volatility_threshold: float = 0.01
    volatility_hold_multiplier: float = 1.5
    enable_market_state_filter: bool = False
    sideways_threshold: float = 0.005
    enable_signal_scoring: bool = False
    signal_score_threshold: float = 0.5
    rsi_score_weight: float = 0.3
    macd_score_weight: float = 0.3
    market_state_score_weight: float = 0.2
    volatility_score_weight: float = 0.2
    enable_regime_adaptive: bool = False
    high_vol_min_hold_mult: float = 2.0
    ranging_disable_entry: bool = False
    ranging_position_mult: float = 0.5
    trending_hold_mult: float = 0.8
    allow_sideways_entry: bool = False
    reduce_in_sideways: bool = False
    reduce_once_on_trending_to_sideways: bool = False
    min_trending_hours_to_reset_reduce: int = 4
    reduce_sideways_cooldown_hours: int = 0
    enable_momentum_reversal: bool = False
    momentum_lookback: int = 20
    reversal_lookback: int = 5
    momentum_threshold: float = 0.01
    reversal_threshold: float = 0.005
    enable_crash_protection: bool = False
    crash_threshold_24h: float = -0.15
    crash_cooldown_hours: int = 24
    crash_reduce_position: bool = False
    crash_position_mult: float = 0.5
    crash_use_atr_trigger: bool = False
    crash_atr_mult: float = 2.0
    flip_trend_signal: bool = False

class TrendShortEnhancedStrategy(BaseStrategy):
    def __init__(self, cfg: TrendShortEnhancedConfig):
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

        self._price_changes: Deque[float] = deque(maxlen=max(100, cfg.rsi_window + 10))
        self._rsi: float | None = None
        self._avg_gain: float | None = None
        self._avg_loss: float | None = None

        self._macd_ema_fast: float | None = None
        self._macd_ema_slow: float | None = None
        self._macd_signal_ema: float | None = None
        self._macd_alpha_fast = 2.0 / (float(cfg.macd_fast) + 1.0)
        self._macd_alpha_slow = 2.0 / (float(cfg.macd_slow) + 1.0)
        self._macd_alpha_signal = 2.0 / (float(cfg.macd_signal) + 1.0)

        self._price_history: Deque[float] = deque(maxlen=max(100, cfg.volatility_window + 10))
        self._volatility: float | None = None

        self._market_state: str = "UNKNOWN"
        self._prev_market_state: str = "UNKNOWN"
        self._prev_ts_ms: int | None = None
        self._bar_ms: int | None = None
        self._trending_since_ts_ms: int | None = None
        self._reduce_applied_for_current_sideways: bool = False
        self._reduce_armed: bool = False
        self._last_reduce_ts_ms: int | None = None

    def _update_regime_state_flags(self, ts_ms: int) -> None:
        if not self.cfg.enable_regime_adaptive:
            return
        if self._market_state in ("TRENDING_UP", "TRENDING_DOWN"):
            if self._prev_market_state not in ("TRENDING_UP", "TRENDING_DOWN"):
                self._trending_since_ts_ms = ts_ms
            if self.cfg.reduce_once_on_trending_to_sideways and self._trending_since_ts_ms is not None:
                stable_ms = int(self.cfg.min_trending_hours_to_reset_reduce) * 3600_000
                if stable_ms > 0 and (ts_ms - self._trending_since_ts_ms) >= stable_ms:
                    cooldown_ms = int(self.cfg.reduce_sideways_cooldown_hours) * 3600_000
                    if cooldown_ms <= 0 or self._last_reduce_ts_ms is None or (ts_ms - self._last_reduce_ts_ms) >= cooldown_ms:
                        self._reduce_armed = True
                    self._reduce_applied_for_current_sideways = False
        else:
            self._trending_since_ts_ms = None
        self._prev_market_state = self._market_state

    def _maybe_apply_sideways_reduction(self, qty: float, ts_ms: int) -> float:
        qty = float(qty)
        if not self.cfg.enable_regime_adaptive or not self.cfg.reduce_in_sideways:
            return qty
        if self._market_state != "SIDEWAYS":
            return qty
        if not self.cfg.reduce_once_on_trending_to_sideways:
            cooldown_ms = int(self.cfg.reduce_sideways_cooldown_hours) * 3600_000
            if cooldown_ms > 0 and self._last_reduce_ts_ms is not None and (ts_ms - self._last_reduce_ts_ms) < cooldown_ms:
                return qty
            qty = float(qty) * float(self.cfg.ranging_position_mult)
            self._last_reduce_ts_ms = ts_ms
            return qty
        if self._reduce_armed and not self._reduce_applied_for_current_sideways:
            cooldown_ms = int(self.cfg.reduce_sideways_cooldown_hours) * 3600_000
            if cooldown_ms > 0 and self._last_reduce_ts_ms is not None and (ts_ms - self._last_reduce_ts_ms) < cooldown_ms:
                return qty
            qty = float(qty) * float(self.cfg.ranging_position_mult)
            self._reduce_applied_for_current_sideways = True
            self._reduce_armed = False
            self._last_reduce_ts_ms = ts_ms
        return qty

    def _update_rsi(self, price: float) -> None:
        if not self.cfg.enable_rsi_confirm:
            return

        if len(self._price_history) > 0:
            change = price - self._price_history[-1]
            self._price_changes.append(change)

        n = int(self.cfg.rsi_window)
        if len(self._price_changes) < n:
            return

        if self._avg_gain is None or self._avg_loss is None:
            gains = [max(0, c) for c in list(self._price_changes)[-n:]]
            losses = [max(0, -c) for c in list(self._price_changes)[-n:]]
            self._avg_gain = sum(gains) / n
            self._avg_loss = sum(losses) / n
        else:
            change = self._price_changes[-1]
            gain = max(0, change)
            loss = max(0, -change)
            self._avg_gain = (self._avg_gain * (n - 1) + gain) / n
            self._avg_loss = (self._avg_loss * (n - 1) + loss) / n

        if self._avg_loss > 0:
            rs = self._avg_gain / self._avg_loss
            self._rsi = 100.0 - (100.0 / (1.0 + rs))
        else:
            self._rsi = 100.0

    def _update_macd(self, price: float) -> None:
        if not self.cfg.enable_macd_confirm:
            return

        if self._macd_ema_fast is None:
            self._macd_ema_fast = float(price)
        else:
            self._macd_ema_fast = (self._macd_alpha_fast * price) + ((1.0 - self._macd_alpha_fast) * self._macd_ema_fast)

        if self._macd_ema_slow is None:
            self._macd_ema_slow = float(price)
        else:
            self._macd_ema_slow = (self._macd_alpha_slow * price) + ((1.0 - self._macd_alpha_slow) * self._macd_ema_slow)

        macd_line = self._macd_ema_fast - self._macd_ema_slow

        if self._macd_signal_ema is None:
            self._macd_signal_ema = macd_line
        else:
            self._macd_signal_ema = (self._macd_alpha_signal * macd_line) + ((1.0 - self._macd_alpha_signal) * self._macd_signal_ema)

    def _update_volatility(self, price: float) -> None:
        self._price_history.append(price)

        if not self.cfg.enable_volatility_adaptive:
            return

        n = int(self.cfg.volatility_window)
        if len(self._price_history) < n + 1:
            return

        prices = list(self._price_history)
        returns = []
        for i in range(1, len(prices)):
            if prices[i - 1] > 0:
                returns.append((prices[i] - prices[i - 1]) / prices[i - 1])

        if len(returns) >= n:
            recent_returns = returns[-n:]
            mean_ret = sum(recent_returns) / len(recent_returns)
            variance = sum((r - mean_ret) ** 2 for r in recent_returns) / len(recent_returns)
            self._volatility = math.sqrt(variance)

    def _update_market_state(self) -> None:
        if not self.cfg.enable_market_state_filter:
            self._market_state = "UNKNOWN"
            return

        if self._ema_fast is None or self._ema_slow is None:
            self._market_state = "UNKNOWN"
            return

        trend_diff = (self._ema_fast - self._ema_slow) / self._ema_slow if self._ema_slow > 0 else 0

        if abs(trend_diff) < self.cfg.sideways_threshold:
            self._market_state = "SIDEWAYS"
        elif trend_diff > 0:
            self._market_state = "TRENDING_UP"
        else:
            self._market_state = "TRENDING_DOWN"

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

    def _check_rsi_confirm(self, want_hedge: bool) -> bool:
        if not self.cfg.enable_rsi_confirm:
            return True
        if self._rsi is None:
            return True
        if want_hedge and self._rsi < self.cfg.rsi_oversold:
            return False
        return True

    def _check_macd_confirm(self, want_hedge: bool) -> bool:
        if not self.cfg.enable_macd_confirm:
            return True
        if self._macd_ema_fast is None or self._macd_ema_slow is None:
            return True
        macd_line = self._macd_ema_fast - self._macd_ema_slow
        if want_hedge and macd_line > 0:
            return False
        return True

    def _check_market_state(self, want_hedge: bool) -> bool:
        if not self.cfg.enable_market_state_filter:
            return True
        if want_hedge and self._last_state == "FLAT" and self._market_state == "SIDEWAYS":
            if self.cfg.enable_regime_adaptive and self.cfg.allow_sideways_entry and 0.0 < float(self.cfg.ranging_position_mult) < 1.0:
                return True
            return False
        return True

    def _calculate_signal_score(self, want_hedge: bool) -> float:
        if not self.cfg.enable_signal_scoring:
            return 1.0

        score = 0.5

        if self.cfg.enable_rsi_confirm and self._rsi is not None:
            rsi_score = 0.0
            if want_hedge:
                if self._rsi > self.cfg.rsi_overbought:
                    rsi_score = 0.8 + 0.2 * min(1.0, (self._rsi - self.cfg.rsi_overbought) / 20.0)
                elif self._rsi < self.cfg.rsi_oversold:
                    rsi_score = 0.2 - 0.2 * min(1.0, (self.cfg.rsi_oversold - self._rsi) / 20.0)
                else:
                    rsi_score = 0.5 + 0.3 * (self._rsi - 50.0) / 50.0
            score += (rsi_score - 0.5) * self.cfg.rsi_score_weight

        if self.cfg.enable_macd_confirm and self._macd_ema_fast is not None and self._macd_ema_slow is not None:
            macd_line = self._macd_ema_fast - self._macd_ema_slow
            macd_score = 0.0
            if want_hedge:
                if macd_line < 0:
                    macd_score = 0.7 + 0.3 * min(1.0, abs(macd_line) / (self._ema_slow * 0.01 if self._ema_slow else 1.0))
                else:
                    macd_score = 0.3 - 0.3 * min(1.0, macd_line / (self._ema_slow * 0.01 if self._ema_slow else 1.0))
            score += (macd_score - 0.5) * self.cfg.macd_score_weight

        if self.cfg.enable_market_state_filter:
            state_score = 0.5
            if want_hedge:
                if self._market_state == "TRENDING_DOWN":
                    state_score = 0.9
                elif self._market_state == "TRENDING_UP":
                    state_score = 0.3
                elif self._market_state == "SIDEWAYS":
                    state_score = 0.4
            score += (state_score - 0.5) * self.cfg.market_state_score_weight

        if self.cfg.enable_volatility_adaptive and self._volatility is not None:
            vol_score = 0.5
            if self._volatility > self.cfg.high_volatility_threshold:
                vol_score = 0.6
            elif self._volatility < self.cfg.low_volatility_threshold:
                vol_score = 0.4
            score += (vol_score - 0.5) * self.cfg.volatility_score_weight

        return max(0.0, min(1.0, score))

    def _check_momentum_reversal(self) -> Optional[str]:
        if not self.cfg.enable_momentum_reversal:
            return None

        prices = list(self._price_history)
        if len(prices) < self.cfg.momentum_lookback + 1:
            return None

        old_price = prices[-(self.cfg.momentum_lookback + 1)]
        if old_price <= 0:
            return None
        momentum = (prices[-1] - old_price) / old_price

        if len(prices) >= self.cfg.reversal_lookback + 2:
            recent_returns = []
            for i in range(-self.cfg.reversal_lookback, 0):
                if prices[i - 1] > 0:
                    recent_returns.append((prices[i] - prices[i - 1]) / prices[i - 1])
            if recent_returns:
                reversal_signal = sum(recent_returns) / len(recent_returns)
            else:
                return None
        else:
            return None

        if momentum > self.cfg.momentum_threshold and reversal_signal < -self.cfg.reversal_threshold:
            return "MOMENTUM_WEAKENING_UP"

        if momentum < -self.cfg.momentum_threshold and reversal_signal > self.cfg.reversal_threshold:
            return "MOMENTUM_WEAKENING_DOWN"

        return None

    def _current_atr(self) -> float | None:
        n = max(1, int(self.cfg.adx_window))
        if self._tr_smooth is None:
            return None
        if int(self._dm_init_n) < n:
            return None
        return float(self._tr_smooth) / float(n) if n > 0 else None

    def _check_crash_protection(self, ts_ms: int) -> bool:
        if not self.cfg.enable_crash_protection:
            return False

        if hasattr(self, "_crash_triggered") and self._crash_triggered:
            if hasattr(self, "_crash_trigger_ts") and self._crash_trigger_ts:
                cooldown_ms = self.cfg.crash_cooldown_hours * 3600 * 1000
                if (ts_ms - self._crash_trigger_ts) < cooldown_ms:
                    return True
                else:
                    self._crash_triggered = False

        bar_ms = int(self._bar_ms) if self._bar_ms is not None and int(self._bar_ms) > 0 else 3600_000
        bars_24h = max(1, int((24 * 3600_000) / bar_ms))
        lookback = min(bars_24h, len(self._price_history) - 1)
        if lookback < 2:
            return False

        prices = list(self._price_history)
        if prices[-lookback - 1] > 0:
            change_24h = (prices[-1] - prices[-lookback - 1]) / prices[-lookback - 1]
            threshold = float(self.cfg.crash_threshold_24h)
            if bool(self.cfg.crash_use_atr_trigger):
                atr = self._current_atr()
                ref = float(prices[-lookback - 1])
                if atr is not None and ref > 0:
                    threshold = -abs(float(self.cfg.crash_atr_mult)) * float(atr) / ref
            if change_24h < threshold:
                if not hasattr(self, "_crash_triggered"):
                    self._crash_triggered = False
                    self._crash_trigger_ts = None
                self._crash_triggered = True
                self._crash_trigger_ts = ts_ms
                return True

        return False

    def _get_adaptive_min_hold(self) -> int:
        base_hold = int(self.cfg.min_hold_hours)

        if self.cfg.enable_regime_adaptive:
            if self._volatility and self._volatility > self.cfg.high_volatility_threshold:
                return int(base_hold * self.cfg.high_vol_min_hold_mult)
            elif self._market_state in ("TRENDING_UP", "TRENDING_DOWN"):
                return int(base_hold * self.cfg.trending_hold_mult)

        if not self.cfg.enable_volatility_adaptive or self._volatility is None:
            return base_hold

        if self._volatility > self.cfg.high_volatility_threshold:
            return int(base_hold * self.cfg.volatility_hold_multiplier)
        elif self._volatility < self.cfg.low_volatility_threshold:
            return int(base_hold * 1.2)
        return base_hold

    def on_market_data(self, data: MarketData, current_positions: Dict[str, Position]) -> Optional[TargetPosition]:
        if data.symbol != self.cfg.symbol:
            return None

        px = float(data.perp_close or 0.0) if float(data.perp_close or 0.0) > 0 else float(data.perp_price)

        # 更新所有指标
        self._update_ema(px)
        hi = float(data.perp_high or 0.0) if float(data.perp_high or 0.0) > 0 else px
        lo = float(data.perp_low or 0.0) if float(data.perp_low or 0.0) > 0 else px
        self._update_adx(hi, lo, px)
        self._update_rsi(px)
        self._update_macd(px)
        self._update_volatility(px)
        self._update_market_state()

        if self._ema_fast is None or self._ema_slow is None:
            return None

        ts_ms = int(data.timestamp)
        if self._prev_ts_ms is not None:
            dt = int(ts_ms) - int(self._prev_ts_ms)
            if dt > 0:
                self._bar_ms = dt
        self._prev_ts_ms = int(ts_ms)
        self._update_regime_state_flags(ts_ms)
        crash_active = self._check_crash_protection(ts_ms)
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
        if bool(self.cfg.flip_trend_signal):
            enter_hedge = fast > (slow * (1.0 + eps))
            exit_hedge = fast < (slow * (1.0 - eps))
        else:
            enter_hedge = fast < (slow * (1.0 - eps))
            exit_hedge = fast > (slow * (1.0 + eps))
        want_hedge = enter_hedge if self._last_state == "FLAT" else (not exit_hedge)
        risk_exit = bool(want_hedge and max_pay > 0 and funding_rate < -abs(max_pay))

        if want_hedge and self._last_state == "FLAT":
            if self.cfg.enable_signal_scoring:
                signal_score = self._calculate_signal_score(want_hedge)
                if signal_score < self.cfg.signal_score_threshold:
                    want_hedge = False
            else:
                if not self._check_rsi_confirm(want_hedge):
                    want_hedge = False
                if not self._check_macd_confirm(want_hedge):
                    want_hedge = False
                if not self._check_market_state(want_hedge):
                    want_hedge = False

            if self.cfg.enable_regime_adaptive and self.cfg.ranging_disable_entry:
                if self._market_state == "SIDEWAYS":
                    want_hedge = False

            momentum_signal = self._check_momentum_reversal()
            if momentum_signal == "MOMENTUM_WEAKENING_DOWN":
                want_hedge = False

            if crash_active:
                want_hedge = False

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

            adaptive_min_hold = self._get_adaptive_min_hold()
            min_hold_ms = int(float(adaptive_min_hold) * 3600 * 1000)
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
        qty = self._maybe_apply_sideways_reduction(qty, ts_ms)
        if crash_active and self.cfg.enable_crash_protection and self.cfg.crash_reduce_position:
            m = max(0.0, min(1.0, float(self.cfg.crash_position_mult)))
            qty = float(qty) * float(m)

        if state_changed:
            self._last_state = "HEDGE"
            self._last_state_change_ts_ms = ts_ms
        return TargetPosition(symbol=data.symbol, target_spot_qty=qty, target_perp_qty=-qty)

    def get_indicators(self) -> Dict[str, Any]:
        indicators: Dict[str, Any] = {
            "ema_fast": self._ema_fast,
            "ema_slow": self._ema_slow,
            "adx": self._adx,
            "rsi": self._rsi,
            "macd_line": (self._macd_ema_fast - self._macd_ema_slow) if (self._macd_ema_fast and self._macd_ema_slow) else None,
            "macd_signal": self._macd_signal_ema,
            "volatility": self._volatility,
            "market_state": self._market_state,
            "last_state": self._last_state,
        }
        if self.cfg.enable_signal_scoring:
            indicators["signal_score"] = self._calculate_signal_score(True)
        if self.cfg.enable_momentum_reversal:
            indicators["momentum_reversal"] = self._check_momentum_reversal()
        if self.cfg.enable_crash_protection:
            indicators["crash_triggered"] = getattr(self, "_crash_triggered", False)
        return indicators
