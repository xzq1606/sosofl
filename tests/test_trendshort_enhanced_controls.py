import unittest

from src.core.models import MarketData
from src.strategies.trend_short_enhanced import TrendShortEnhancedConfig, TrendShortEnhancedStrategy


class TestTrendShortEnhancedControls(unittest.TestCase):
    def test_signal_scoring_threshold_can_block_entry(self):
        cfg = TrendShortEnhancedConfig(
            symbol="BTC/USDT",
            fast_window=2,
            slow_window=4,
            min_hold_hours=0,
            max_funding_pay_rate=0.0,
            enable_market_state_filter=True,
            sideways_threshold=10.0,
            enable_signal_scoring=True,
            signal_score_threshold=0.6,
            enable_rsi_confirm=False,
            enable_macd_confirm=False,
            enable_volatility_adaptive=False,
        )
        strat = TrendShortEnhancedStrategy(cfg)
        p0 = MarketData(timestamp=0, symbol="BTC/USDT", spot_price=100.0, perp_price=100.0, funding_rate=0.0)
        p1 = MarketData(timestamp=3600_000, symbol="BTC/USDT", spot_price=90.0, perp_price=90.0, funding_rate=0.0)
        _ = strat.on_market_data(p0, {})
        t = strat.on_market_data(p1, {})
        self.assertIsNone(t)

    def test_crash_protection_uses_bar_interval_for_24h_lookback(self):
        cfg = TrendShortEnhancedConfig(
            symbol="BTC/USDT",
            fast_window=2,
            slow_window=4,
            min_hold_hours=0,
            max_funding_pay_rate=0.0,
            enable_crash_protection=True,
            crash_threshold_24h=-0.1,
            crash_cooldown_hours=24,
            enable_signal_scoring=True,
            signal_score_threshold=0.0,
        )
        strat = TrendShortEnhancedStrategy(cfg)

        p0 = MarketData(timestamp=0, symbol="BTC/USDT", spot_price=100.0, perp_price=100.0, funding_rate=0.0)
        p1 = MarketData(timestamp=3600_000, symbol="BTC/USDT", spot_price=100.0, perp_price=100.0, funding_rate=0.0)
        p2 = MarketData(timestamp=2 * 3600_000, symbol="BTC/USDT", spot_price=80.0, perp_price=80.0, funding_rate=0.0)
        _ = strat.on_market_data(p0, {})
        _ = strat.on_market_data(p1, {})
        t = strat.on_market_data(p2, {})
        self.assertIsNone(t)

    def test_regime_adaptive_can_reduce_position_in_sideways(self):
        cfg = TrendShortEnhancedConfig(
            symbol="BTC/USDT",
            fast_window=2,
            slow_window=4,
            min_hold_hours=0,
            max_capital=10000.0,
            leverage=1.0,
            max_funding_pay_rate=0.0,
            enable_regime_adaptive=True,
            enable_market_state_filter=True,
            sideways_threshold=10.0,
            ranging_position_mult=0.5,
            allow_sideways_entry=True,
            reduce_in_sideways=True,
        )
        strat = TrendShortEnhancedStrategy(cfg)
        p0 = MarketData(timestamp=0, symbol="BTC/USDT", spot_price=100.0, perp_price=100.0, funding_rate=0.0)
        p1 = MarketData(timestamp=3600_000, symbol="BTC/USDT", spot_price=90.0, perp_price=90.0, funding_rate=0.0)
        _ = strat.on_market_data(p0, {})
        t = strat.on_market_data(p1, {})
        self.assertIsNotNone(t)
        self.assertAlmostEqual(float(t.target_spot_qty), (10000.0 / 90.0) * 0.5, places=9)

    def test_regime_adaptive_respects_disallow_sideways_entry(self):
        cfg = TrendShortEnhancedConfig(
            symbol="BTC/USDT",
            fast_window=2,
            slow_window=4,
            min_hold_hours=0,
            max_capital=10000.0,
            leverage=1.0,
            max_funding_pay_rate=0.0,
            enable_regime_adaptive=True,
            enable_market_state_filter=True,
            sideways_threshold=10.0,
            ranging_position_mult=0.5,
            allow_sideways_entry=False,
            reduce_in_sideways=True,
        )
        strat = TrendShortEnhancedStrategy(cfg)
        p0 = MarketData(timestamp=0, symbol="BTC/USDT", spot_price=100.0, perp_price=100.0, funding_rate=0.0)
        p1 = MarketData(timestamp=3600_000, symbol="BTC/USDT", spot_price=90.0, perp_price=90.0, funding_rate=0.0)
        _ = strat.on_market_data(p0, {})
        t = strat.on_market_data(p1, {})
        self.assertIsNone(t)

    def test_reduce_once_on_trending_to_sideways_requires_trending_reset(self):
        cfg = TrendShortEnhancedConfig(
            symbol="BTC/USDT",
            fast_window=2,
            slow_window=4,
            min_hold_hours=0,
            max_capital=10000.0,
            leverage=1.0,
            max_funding_pay_rate=0.0,
            enable_regime_adaptive=True,
            enable_market_state_filter=True,
            sideways_threshold=10.0,
            ranging_position_mult=0.5,
            allow_sideways_entry=True,
            reduce_in_sideways=True,
            reduce_once_on_trending_to_sideways=True,
            min_trending_hours_to_reset_reduce=4,
        )
        strat = TrendShortEnhancedStrategy(cfg)
        strat._market_state = "TRENDING_DOWN"
        strat._prev_market_state = "SIDEWAYS"
        strat._update_regime_state_flags(0)
        strat._market_state = "TRENDING_DOWN"
        strat._prev_market_state = "TRENDING_DOWN"
        strat._update_regime_state_flags(4 * 3600_000)

        strat._market_state = "SIDEWAYS"
        strat._prev_market_state = "TRENDING_DOWN"
        strat._update_regime_state_flags(5 * 3600_000)

        q0 = 100.0
        q1 = strat._maybe_apply_sideways_reduction(q0, 5 * 3600_000)
        self.assertAlmostEqual(q1, 50.0, places=9)
        q2 = strat._maybe_apply_sideways_reduction(q0, 6 * 3600_000)
        self.assertAlmostEqual(q2, 100.0, places=9)

        strat._market_state = "TRENDING_DOWN"
        strat._prev_market_state = "SIDEWAYS"
        strat._update_regime_state_flags(9 * 3600_000)
        strat._market_state = "TRENDING_DOWN"
        strat._prev_market_state = "TRENDING_DOWN"
        strat._update_regime_state_flags(13 * 3600_000)
        strat._market_state = "SIDEWAYS"
        strat._prev_market_state = "TRENDING_DOWN"
        strat._update_regime_state_flags(14 * 3600_000)
        q3 = strat._maybe_apply_sideways_reduction(q0, 14 * 3600_000)
        self.assertAlmostEqual(q3, 50.0, places=9)

    def test_sideways_reduce_cooldown_blocks_rearm(self):
        cfg = TrendShortEnhancedConfig(
            symbol="BTC/USDT",
            fast_window=2,
            slow_window=4,
            min_hold_hours=0,
            max_capital=10000.0,
            leverage=1.0,
            max_funding_pay_rate=0.0,
            enable_regime_adaptive=True,
            enable_market_state_filter=True,
            sideways_threshold=10.0,
            ranging_position_mult=0.5,
            allow_sideways_entry=True,
            reduce_in_sideways=True,
            reduce_once_on_trending_to_sideways=True,
            min_trending_hours_to_reset_reduce=4,
            reduce_sideways_cooldown_hours=24,
        )
        strat = TrendShortEnhancedStrategy(cfg)
        strat._market_state = "TRENDING_DOWN"
        strat._prev_market_state = "SIDEWAYS"
        strat._update_regime_state_flags(0)
        strat._market_state = "TRENDING_DOWN"
        strat._prev_market_state = "TRENDING_DOWN"
        strat._update_regime_state_flags(4 * 3600_000)
        strat._market_state = "SIDEWAYS"
        strat._prev_market_state = "TRENDING_DOWN"
        strat._update_regime_state_flags(5 * 3600_000)

        q0 = 100.0
        q1 = strat._maybe_apply_sideways_reduction(q0, 5 * 3600_000)
        self.assertAlmostEqual(q1, 50.0, places=9)

        strat._market_state = "TRENDING_DOWN"
        strat._prev_market_state = "SIDEWAYS"
        strat._update_regime_state_flags(9 * 3600_000)
        strat._market_state = "TRENDING_DOWN"
        strat._prev_market_state = "TRENDING_DOWN"
        strat._update_regime_state_flags(13 * 3600_000)
        strat._market_state = "SIDEWAYS"
        strat._prev_market_state = "TRENDING_DOWN"
        strat._update_regime_state_flags(14 * 3600_000)
        q2 = strat._maybe_apply_sideways_reduction(q0, 14 * 3600_000)
        self.assertAlmostEqual(q2, 100.0, places=9)

        strat._market_state = "TRENDING_DOWN"
        strat._prev_market_state = "SIDEWAYS"
        strat._update_regime_state_flags(30 * 3600_000)
        strat._market_state = "TRENDING_DOWN"
        strat._prev_market_state = "TRENDING_DOWN"
        strat._update_regime_state_flags(34 * 3600_000)
        strat._market_state = "SIDEWAYS"
        strat._prev_market_state = "TRENDING_DOWN"
        strat._update_regime_state_flags(35 * 3600_000)
        q3 = strat._maybe_apply_sideways_reduction(q0, 35 * 3600_000)
        self.assertAlmostEqual(q3, 50.0, places=9)

    def test_flip_trend_signal_swaps_entry_exit(self):
        cfg = TrendShortEnhancedConfig(
            symbol="BTC/USDT",
            fast_window=2,
            slow_window=4,
            min_hold_hours=0,
            max_capital=10000.0,
            leverage=1.0,
            max_funding_pay_rate=0.0,
            hysteresis_bps=0.0,
            enable_rsi_confirm=False,
            enable_macd_confirm=False,
            enable_market_state_filter=False,
            flip_trend_signal=True,
        )
        strat = TrendShortEnhancedStrategy(cfg)
        strat._ema_fast = 110.0
        strat._ema_slow = 100.0
        data = MarketData(timestamp=0, symbol="BTC/USDT", spot_price=100.0, perp_price=100.0, funding_rate=0.0)
        t = strat.on_market_data(data, {})
        self.assertIsNotNone(t)


if __name__ == "__main__":
    raise SystemExit(unittest.main())
