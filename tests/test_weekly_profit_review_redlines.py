import json
import tempfile
import unittest
from pathlib import Path


class TestWeeklyProfitReviewRedlines(unittest.TestCase):
    def test_weekly_profit_review_includes_redlines(self):
        from tools.weekly_profit_review import build_report

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "live_pnl_daily.csv").write_text("date,net_income\n2026-01-01,0\n", encoding="utf-8")
            (out / "cost_deviation_report.json").write_text(json.dumps({"ts_ms": 1, "observed": {"fee_bps": 4.0}}, ensure_ascii=False), encoding="utf-8")
            (out / "exec_quality_redline_report.json").write_text(json.dumps({"ts_ms": 2, "ok": True}, ensure_ascii=False), encoding="utf-8")
            (out / "cost_deviation_redline_report.json").write_text(json.dumps({"ts_ms": 3, "ok": False}, ensure_ascii=False), encoding="utf-8")
            (out / "options_expiry_overlay_calibration_report.json").write_text(
                json.dumps({"ts_ms": 4, "summary": {"days": 1}, "recommendations": ["x"]}, ensure_ascii=False),
                encoding="utf-8",
            )

            rep = build_report(str(out))
            self.assertIn("exec_quality_redline", rep)
            self.assertIn("cost_deviation_redline", rep)
            self.assertIn("options_expiry_overlay_calibration", rep)


if __name__ == "__main__":
    unittest.main()
