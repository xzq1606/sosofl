import json
import tempfile
import unittest
from pathlib import Path


class TestExecQualityRedlineReport(unittest.TestCase):
    def test_redline_ok_and_failed(self):
        from tools.exec_quality_redline_report import build_report

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            cfg = out / "cfg.json"
            cfg.write_text(
                json.dumps(
                    {
                        "lookback_days": 5,
                        "min_days": 3,
                        "limits": {"timeout_rate_p90_max": 0.02, "order_error_rate_p90_max": 0.01, "fill_rate_p10_min": 0.5},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            for i in range(1, 6):
                (out / f"exec_quality_daily_2026010{i}.json").write_text(
                    json.dumps(
                        {
                            "date": f"2026010{i}",
                            "metrics": {"orders": 1000, "timeout_order_rate": 0.0, "order_error_count": 0, "fill_rate": 0.9},
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
            rep = build_report(str(out), str(cfg))
            self.assertTrue(bool(rep.get("ok")))

            (out / "exec_quality_daily_20260106.json").write_text(
                json.dumps({"date": "20260106", "metrics": {"orders": 1000, "timeout_order_rate": 0.2, "order_error_count": 0, "fill_rate": 0.9}}, ensure_ascii=False),
                encoding="utf-8",
            )
            rep2 = build_report(str(out), str(cfg))
            self.assertFalse(bool(rep2.get("ok")))


if __name__ == "__main__":
    unittest.main()

