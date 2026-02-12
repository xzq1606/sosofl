import tempfile
import unittest
from pathlib import Path


class TestTrendshortExpiryOverlayBacktestTools(unittest.TestCase):
    def test_overlay_cfg_from_dict(self):
        from tools.research_trendshort_expiry_overlay import _overlay_cfg_from_dict

        cfg = _overlay_cfg_from_dict({"max_notional_multiplier_on_window": 0.5, "enable_gating": False, "gating_logic": "all", "enhance_risk_on_window": True})
        self.assertAlmostEqual(float(cfg.max_notional_multiplier_on_window), 0.5, places=6)
        self.assertFalse(bool(cfg.enable_gating))
        self.assertEqual(str(cfg.gating_logic), "all")
        self.assertTrue(bool(cfg.enhance_risk_on_window))

    def test_ab_compare_runs_shape(self):
        from tools.ab_trendshort_experiment import compare_reports

        a = {"run_id": "baseline", "aggregate": {"mean_return_pct": 1.0, "symbols_ok": 1}, "summaries": [{"ok": True, "symbol": "BTC/USDT", "metrics": {"Net ReturnPct": 1.0}}]}
        b = {"run_id": "overlay", "aggregate": {"mean_return_pct": 0.5, "symbols_ok": 1}, "summaries": [{"ok": True, "symbol": "BTC/USDT", "metrics": {"Net ReturnPct": 0.5}}]}
        rep = compare_reports(a, b, "BASELINE", "OVERLAY")
        self.assertEqual(rep["kind"], "AB_COMPARE_TREND_SHORT")
