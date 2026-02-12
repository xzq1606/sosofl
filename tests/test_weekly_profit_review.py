import tempfile
import unittest
from pathlib import Path


class TestWeeklyProfitReview(unittest.TestCase):
    def test_weekly_pnl_parsing(self):
        from tools.weekly_profit_review import _pnl_week
        from datetime import date

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "live_pnl_daily.csv").write_text(
                "date,net_income\n2026-01-01,1.0\n2026-01-02,-2.0\n2026-01-03,0.0\n",
                encoding="utf-8",
            )
            rep = _pnl_week(root, date(2026, 1, 1), date(2026, 1, 7))
            self.assertEqual(int(rep["rows"]), 3)
            self.assertAlmostEqual(float(rep["sum_net_income"]), -1.0, places=6)
            self.assertEqual(int(rep["pos_days"]), 1)
            self.assertEqual(int(rep["neg_days"]), 1)

    def test_build_report_includes_m14_section(self):
        from tools.weekly_profit_review import build_report

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "live_pnl_daily.csv").write_text("date,net_income\n2026-01-01,1.0\n2026-01-02,2.0\n", encoding="utf-8")
            (root / "m14_profitability_report.json").write_text(
                '{"ok":true,"status":"PASS","window_days":7,"days_covered":2,"sum_net_income":3.0,"max_drawdown_abs":0.0,"latest_date":"2026-01-02"}\n',
                encoding="utf-8",
            )
            rep = build_report(str(root))
            self.assertTrue(isinstance(rep.get("m14"), dict))
            self.assertIn("cfg_path", rep.get("m14"))
            self.assertIn("profitability_report", rep.get("m14"))
