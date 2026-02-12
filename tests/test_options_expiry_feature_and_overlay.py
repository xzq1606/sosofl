import json
import tempfile
import unittest
from pathlib import Path


class TestOptionsExpiryFeatureAndOverlay(unittest.TestCase):
    def test_feature_computer_window(self):
        from src.features.options_expiry import OptionsExpiryFeatureComputer

        with tempfile.TemporaryDirectory() as d:
            cal = Path(d) / "cal.json"
            cal.write_text(json.dumps({"events": [{"ts_ms": 1000, "label": "e", "products": ["BTC"]}]}), encoding="utf-8")
            comp = OptionsExpiryFeatureComputer(str(cal), window_hours=1.0)
            f = comp.update("BTC/USDT", 1000)
            self.assertTrue(f.in_window)
            self.assertTrue(f.is_expiry_day)
            self.assertEqual(f.product_type, "BTC")

    def test_overlay_scales_qty(self):
        from src.core.models import MarketData, InstrumentType, Position
        from src.strategies.trend_short import TrendShortConfig
        from src.strategies.trend_short_expiry_overlay import TrendShortExpiryOverlayConfig, TrendShortExpiryOverlayStrategy

        with tempfile.TemporaryDirectory() as d:
            cal = Path(d) / "cal.json"
            cal.write_text(json.dumps({"events": [{"ts_ms": 2000, "label": "e", "products": ["BTC"]}]}), encoding="utf-8")
            base = TrendShortConfig(symbol="BTC/USDT", max_capital=1000.0, leverage=1.0)
            strat = TrendShortExpiryOverlayStrategy(TrendShortExpiryOverlayConfig(base=base, calendar_path=str(cal), expiry_window_hours=48.0))
            pos = {"x": Position(symbol="BTC/USDT", instrument_type=InstrumentType.PERP, qty=0.0, entry_price=0.0)}

            md0 = MarketData(timestamp=1000, symbol="BTC/USDT", spot_price=100.0, perp_price=100.0, perp_high=100.0, perp_low=100.0, perp_close=100.0, funding_rate=0.0)
            self.assertIsNone(strat.on_market_data(md0, pos))
            md1 = MarketData(timestamp=2000, symbol="BTC/USDT", spot_price=50.0, perp_price=50.0, perp_high=50.0, perp_low=50.0, perp_close=50.0, funding_rate=0.0)
            t = strat.on_market_data(md1, pos)
            self.assertIsNotNone(t)
            self.assertLess(float(t.target_spot_qty), 20.0 + 1e-9)

    def test_gating_fail_still_reduces_risk(self):
        from src.signals.options_expiry_overlay import OptionsExpiryOverlayConfig, OptionsExpiryRiskOverlay
        from src.features.options_expiry import OptionsExpiryFeature

        ov = OptionsExpiryRiskOverlay(
            OptionsExpiryOverlayConfig(
                expiry_window_hours=48.0,
                reduce_risk_on_window=True,
                max_notional_multiplier_on_window=0.5,
                leverage_multiplier_on_window=0.5,
                enable_gating=True,
                min_abs_return_1h_for_action=0.9,
            )
        )
        feat = OptionsExpiryFeature(
            ts_ms=1,
            symbol="BTC/USDT",
            product_type="BTC",
            nearest_expiry_ts_ms=2,
            hours_to_expiry=0.0,
            in_window=True,
            is_expiry_day=True,
            expiry_label="e",
        )
        dec = ov.update(1, "BTC/USDT", {"expiry": feat, "abs_return_1h": 0.1})
        self.assertTrue(bool(dec.want_position))
        self.assertAlmostEqual(float((dec.meta or {}).get("max_notional_multiplier")), 0.5, places=6)
        self.assertFalse(bool(((dec.meta or {}).get("gating") or {}).get("passed", True)))

    def test_gating_pass_can_enable_enhance(self):
        from src.signals.options_expiry_overlay import OptionsExpiryOverlayConfig, OptionsExpiryRiskOverlay
        from src.features.options_expiry import OptionsExpiryFeature

        ov = OptionsExpiryRiskOverlay(
            OptionsExpiryOverlayConfig(
                expiry_window_hours=48.0,
                reduce_risk_on_window=True,
                max_notional_multiplier_on_window=0.5,
                leverage_multiplier_on_window=0.5,
                enable_gating=True,
                min_abs_return_1h_for_action=0.05,
                enhance_risk_on_window=True,
                max_notional_multiplier_on_window_enhance=1.5,
                leverage_multiplier_on_window_enhance=1.4,
            )
        )
        feat = OptionsExpiryFeature(
            ts_ms=1,
            symbol="BTC/USDT",
            product_type="BTC",
            nearest_expiry_ts_ms=2,
            hours_to_expiry=0.0,
            in_window=True,
            is_expiry_day=True,
            expiry_label="e",
        )
        dec = ov.update(1, "BTC/USDT", {"expiry": feat, "abs_return_1h": 0.1})
        self.assertTrue(bool(dec.want_position))
        self.assertAlmostEqual(float((dec.meta or {}).get("max_notional_multiplier")), 1.5, places=6)

    def test_gating_fail_with_enhance_true_falls_back_to_reduce(self):
        from src.signals.options_expiry_overlay import OptionsExpiryOverlayConfig, OptionsExpiryRiskOverlay
        from src.features.options_expiry import OptionsExpiryFeature

        ov = OptionsExpiryRiskOverlay(
            OptionsExpiryOverlayConfig(
                expiry_window_hours=48.0,
                reduce_risk_on_window=True,
                max_notional_multiplier_on_window=0.5,
                leverage_multiplier_on_window=0.5,
                enable_gating=True,
                min_abs_return_1h_for_action=0.9,
                min_range_1h_for_action=999.0,
                min_abs_funding_z_for_action=999.0,
                enhance_risk_on_window=True,
                max_notional_multiplier_on_window_enhance=1.5,
                leverage_multiplier_on_window_enhance=1.4,
            )
        )
        feat = OptionsExpiryFeature(
            ts_ms=1,
            symbol="BTC/USDT",
            product_type="BTC",
            nearest_expiry_ts_ms=2,
            hours_to_expiry=0.0,
            in_window=True,
            is_expiry_day=True,
            expiry_label="e",
        )
        dec = ov.update(1, "BTC/USDT", {"expiry": feat, "abs_return_1h": 0.1})
        self.assertTrue(bool(dec.want_position))
        self.assertAlmostEqual(float((dec.meta or {}).get("max_notional_multiplier")), 0.5, places=6)
