import json
import tempfile
import unittest
from pathlib import Path


class TestM14CalibrationReport(unittest.TestCase):
    def test_build_report_with_minimal_inputs(self):
        import tools.m14_calibration_report as cr

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "live_pnl_daily.csv").write_text("date,net_income\n2026-01-01,1.0\n2026-01-02,-0.5\n", encoding="utf-8")
            (out / "daily_attribution.json").write_text(json.dumps({"date": "2026-01-02", "coverage": {"abs_income_symbol_ratio": 0.92}}, ensure_ascii=False), encoding="utf-8")
            (out / "cost_deviation_report.json").write_text(
                json.dumps({"date": "2026-01-02", "inputs": {"trade_notional_usdt": 10000}, "deviation": {"fee_bps": 1.2, "adverse_slippage_bps_mean": 0.8}}, ensure_ascii=False),
                encoding="utf-8",
            )
            rep = cr.build_report(out, window_days=7, min_days_covered=2, suggest_enable_explainability=True)
            self.assertTrue(bool(rep.get("ok_data", False)))
            cfg = rep.get("recommended_cfg") or {}
            self.assertEqual(int(cfg.get("window_days")), 7)
            self.assertEqual(int(cfg.get("min_days_covered")), 2)
            self.assertIn("min_sum_net_income", cfg)
            self.assertIn("max_drawdown_abs", cfg)

    def test_build_report_flags_missing_daily_csv(self):
        import tools.m14_calibration_report as cr

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            rep = cr.build_report(out, window_days=7, min_days_covered=3, suggest_enable_explainability=False)
            self.assertFalse(bool(rep.get("ok_data", True)))
            issues = rep.get("issues") or []
            self.assertIn("missing_live_pnl_daily_csv", list(issues))

