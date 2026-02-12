import json
import tempfile
import unittest
from pathlib import Path


class TestResearchGuardrailsReport(unittest.TestCase):
    def test_build_report_warn_when_missing(self):
        import tools.research_guardrails_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "observe"}, ensure_ascii=False), encoding="utf-8")
            rep = r.build_report(str(out), str(cfg))
            self.assertFalse(bool(rep.get("ok_data", True)))
            self.assertEqual(str(rep.get("status")), "WARN")

    def test_build_report_warn_on_low_symbols(self):
        import tools.research_guardrails_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "strategy_screening_report.json").write_text(
                json.dumps(
                    {
                        "global_top": [
                            {"sharpe_avg": 2.0, "ann_log_return": 1.0, "ann_log_return_std": 0.1, "symbols": 1},
                            {"sharpe_avg": 1.5, "ann_log_return": 0.7, "ann_log_return_std": 0.2, "symbols": 1},
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            cfg = out / "cfg.json"
            cfg.write_text(
                json.dumps(
                    {"version": 1, "mode": "observe", "constraints": {"min_symbols_global": 5, "min_sharpe_avg": 0.1}},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rep = r.build_report(str(out), str(cfg))
            self.assertTrue(bool(rep.get("ok_data", False)))
            self.assertEqual(str(rep.get("status")), "WARN")
            acts = rep.get("suggested_actions") or []
            self.assertFalse(bool(acts))

    def test_build_report_fail_in_enforce_mode(self):
        import tools.research_guardrails_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "strategy_screening_report.json").write_text(
                json.dumps({"global_top": [{"sharpe_avg": 0.0, "ann_log_return": 0.0, "ann_log_return_std": 10.0, "symbols": 1}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "enforce", "constraints": {"min_symbols_global": 5, "min_sharpe_avg": 1.0}}, ensure_ascii=False), encoding="utf-8")
            rep = r.build_report(str(out), str(cfg))
            self.assertEqual(str(rep.get("mode")), "enforce")
            self.assertEqual(str(rep.get("status")), "FAIL")
