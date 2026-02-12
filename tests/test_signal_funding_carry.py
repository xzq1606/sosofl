import unittest

from src.core.models import MarketData
from src.features.funding import FundingFeatureComputer
from src.signals.base import SignalDecision, SignalProvider
from src.signals.funding_carry import FundingCarrySignal, FundingCarrySignalConfig
from src.strategies.signal_carry import SignalCarryConfig, SignalCarryStrategy


class _ConstSignal(SignalProvider):
    def __init__(self, want: bool):
        self.want = bool(want)

    def update(self, ts_ms: int, symbol: str, features):
        return SignalDecision(want_position=self.want)


class TestSignalFundingCarry(unittest.TestCase):
    def test_funding_features_hold_last_nonzero(self):
        fc = FundingFeatureComputer(ema_alpha=1.0, mean_window=3, hold_last_nonzero=True)
        a = fc.update(0.01)
        self.assertAlmostEqual(a.funding_rate, 0.01, places=12)
        b = fc.update(0.0)
        self.assertAlmostEqual(b.funding_rate, 0.01, places=12)
        c = fc.update(-0.02)
        self.assertAlmostEqual(c.funding_rate, -0.02, places=12)
        d = fc.update(0.0)
        self.assertAlmostEqual(d.funding_rate, -0.02, places=12)

    def test_funding_carry_signal_hysteresis_and_min_hold(self):
        sig = FundingCarrySignal(FundingCarrySignalConfig(enter_funding_rate=0.001, exit_funding_rate=0.0, use_ema=False, min_hold_hours=1))
        fc = FundingFeatureComputer(ema_alpha=1.0, mean_window=3, hold_last_nonzero=False)
        f0 = fc.update(0.002)
        d0 = sig.update(0, "X/USDT", f0)
        self.assertTrue(d0.want_position)

        f1 = fc.update(-0.001)
        d1 = sig.update(30 * 60_000, "X/USDT", f1)
        self.assertTrue(d1.want_position)

        f2 = fc.update(-0.001)
        d2 = sig.update(2 * 3600_000, "X/USDT", f2)
        self.assertFalse(d2.want_position)

    def test_signal_carry_uses_entry_qty_when_enabled(self):
        cfg = SignalCarryConfig(symbol="BTC/USDT", target_notional=1000.0, use_entry_qty=True)
        strat = SignalCarryStrategy(cfg, _ConstSignal(True))
        p0 = MarketData(timestamp=0, symbol="BTC/USDT", spot_price=100.0, perp_price=100.0, funding_rate=0.01)
        t0 = strat.on_market_data(p0, {})
        self.assertIsNotNone(t0)
        self.assertAlmostEqual(float(t0.target_spot_qty), 10.0, places=9)

        p1 = MarketData(timestamp=3600_000, symbol="BTC/USDT", spot_price=200.0, perp_price=200.0, funding_rate=0.01)
        t1 = strat.on_market_data(p1, {})
        self.assertIsNotNone(t1)
        self.assertAlmostEqual(float(t1.target_spot_qty), 10.0, places=9)
