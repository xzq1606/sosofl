import unittest

from src.core.backtest_engine import BacktestEngine
from src.core.models import InstrumentType, MarketData, Position, TargetPosition
from src.strategies.trend_short import TrendShortConfig, TrendShortStrategy


class _StaticTargetStrategy:
    def __init__(self, symbol: str, spot_qty: float, perp_qty: float):
        self.symbol = symbol
        self.spot_qty = float(spot_qty)
        self.perp_qty = float(perp_qty)

    def on_market_data(self, data, current_positions):
        if data.symbol != self.symbol:
            return None
        return TargetPosition(symbol=data.symbol, target_spot_qty=self.spot_qty, target_perp_qty=self.perp_qty)


class TestTrendShortControls(unittest.TestCase):
    def test_backtest_engine_deadband_skips_tiny_trades(self):
        strat = _StaticTargetStrategy("BTC/USDT", spot_qty=0.0, perp_qty=0.00001)
        engine = BacktestEngine(strat, initial_cash=10000.0, rebalance_deadband_bps=30.0, min_notional_diff=5.0)
        md = MarketData(timestamp=0, symbol="BTC/USDT", spot_price=100000.0, perp_price=100000.0, funding_rate=0.0)
        engine.run([md])
        self.assertEqual(len(engine.accountant.trades), 0)

    def test_trendshort_min_hold_blocks_fast_state_flip(self):
        cfg = TrendShortConfig(
            symbol="BTC/USDT",
            fast_window=2,
            slow_window=10,
            max_capital=10000.0,
            leverage=1.0,
            min_hold_hours=8,
            max_funding_pay_rate=0.0,
            trade_only_on_funding_time=False,
        )
        strat = TrendShortStrategy(cfg)

        p0 = MarketData(timestamp=0, symbol="BTC/USDT", spot_price=100.0, perp_price=100.0, funding_rate=0.0)
        p1 = MarketData(timestamp=3600_000, symbol="BTC/USDT", spot_price=70.0, perp_price=70.0, funding_rate=0.0)
        t1 = strat.on_market_data(p0, {})
        self.assertIsNone(t1)
        t2 = strat.on_market_data(p1, {})
        self.assertIsNotNone(t2)
        assert t2 is not None
        self.assertGreater(t2.target_spot_qty, 0)
        self.assertLess(t2.target_perp_qty, 0)

        cur = {
            f"BTC/USDT_{InstrumentType.SPOT.value}": Position(
                symbol="BTC/USDT", instrument_type=InstrumentType.SPOT, qty=float(t2.target_spot_qty), entry_price=70.0
            ),
            f"BTC/USDT_{InstrumentType.PERP.value}": Position(
                symbol="BTC/USDT", instrument_type=InstrumentType.PERP, qty=float(t2.target_perp_qty), entry_price=70.0
            ),
        }

        p2 = MarketData(timestamp=2 * 3600_000, symbol="BTC/USDT", spot_price=130.0, perp_price=130.0, funding_rate=0.0)
        t3 = strat.on_market_data(p2, cur)
        self.assertIsNone(t3)

    def test_trendshort_funding_filter_forces_exit_even_with_hold(self):
        cfg = TrendShortConfig(
            symbol="BTC/USDT",
            fast_window=2,
            slow_window=10,
            max_capital=10000.0,
            leverage=1.0,
            min_hold_hours=24,
            max_funding_pay_rate=0.00005,
            trade_only_on_funding_time=False,
        )
        strat = TrendShortStrategy(cfg)

        p0 = MarketData(timestamp=0, symbol="BTC/USDT", spot_price=100.0, perp_price=100.0, funding_rate=0.0)
        p1 = MarketData(timestamp=3600_000, symbol="BTC/USDT", spot_price=70.0, perp_price=70.0, funding_rate=0.0)
        _ = strat.on_market_data(p0, {})
        t_enter = strat.on_market_data(p1, {})
        self.assertIsNotNone(t_enter)
        assert t_enter is not None

        cur = {
            f"BTC/USDT_{InstrumentType.SPOT.value}": Position(
                symbol="BTC/USDT",
                instrument_type=InstrumentType.SPOT,
                qty=float(t_enter.target_spot_qty),
                entry_price=70.0,
            ),
            f"BTC/USDT_{InstrumentType.PERP.value}": Position(
                symbol="BTC/USDT",
                instrument_type=InstrumentType.PERP,
                qty=float(t_enter.target_perp_qty),
                entry_price=70.0,
            ),
        }

        p2 = MarketData(timestamp=2 * 3600_000, symbol="BTC/USDT", spot_price=69.0, perp_price=69.0, funding_rate=-0.001)
        t_exit = strat.on_market_data(p2, cur)
        self.assertIsNotNone(t_exit)
        assert t_exit is not None
        self.assertEqual(t_exit.target_spot_qty, 0.0)
        self.assertEqual(t_exit.target_perp_qty, 0.0)

    def test_trendshort_hysteresis_reduces_flip_near_cross(self):
        cfg = TrendShortConfig(
            symbol="BTC/USDT",
            fast_window=2,
            slow_window=10,
            max_capital=10000.0,
            leverage=1.0,
            min_hold_hours=0,
            max_funding_pay_rate=0.0,
            trade_only_on_funding_time=False,
            hysteresis_bps=50.0,
        )
        strat = TrendShortStrategy(cfg)

        p0 = MarketData(timestamp=0, symbol="BTC/USDT", spot_price=100.0, perp_price=100.0, funding_rate=0.0)
        p1 = MarketData(timestamp=3600_000, symbol="BTC/USDT", spot_price=80.0, perp_price=80.0, funding_rate=0.0)
        p2 = MarketData(timestamp=2 * 3600_000, symbol="BTC/USDT", spot_price=81.0, perp_price=81.0, funding_rate=0.0)
        p3 = MarketData(timestamp=3 * 3600_000, symbol="BTC/USDT", spot_price=80.5, perp_price=80.5, funding_rate=0.0)

        _ = strat.on_market_data(p0, {})
        t_enter = strat.on_market_data(p1, {})
        self.assertIsNotNone(t_enter)

        cur = {
            f"BTC/USDT_{InstrumentType.SPOT.value}": Position(
                symbol="BTC/USDT", instrument_type=InstrumentType.SPOT, qty=float(t_enter.target_spot_qty), entry_price=80.0
            ),
            f"BTC/USDT_{InstrumentType.PERP.value}": Position(
                symbol="BTC/USDT", instrument_type=InstrumentType.PERP, qty=float(t_enter.target_perp_qty), entry_price=80.0
            ),
        }

        t2 = strat.on_market_data(p2, cur)
        t3 = strat.on_market_data(p3, cur)
        for t in [t2, t3]:
            if t is None:
                continue
            self.assertGreater(t.target_spot_qty, 0.0)
            self.assertLess(t.target_perp_qty, 0.0)

    def test_trendshort_min_adx_blocks_entry_when_trend_is_weak(self):
        cfg = TrendShortConfig(
            symbol="BTC/USDT",
            fast_window=2,
            slow_window=10,
            max_capital=10000.0,
            leverage=1.0,
            min_hold_hours=0,
            max_funding_pay_rate=0.0,
            trade_only_on_funding_time=False,
            adx_window=3,
            min_adx=10.0,
        )
        strat = TrendShortStrategy(cfg)

        p0 = MarketData(timestamp=0, symbol="BTC/USDT", spot_price=100.0, perp_price=100.0, funding_rate=0.0)
        p1 = MarketData(timestamp=3600_000, symbol="BTC/USDT", spot_price=70.0, perp_price=70.0, funding_rate=0.0)
        _ = strat.on_market_data(p0, {})
        t_enter = strat.on_market_data(p1, {})
        self.assertIsNone(t_enter)
