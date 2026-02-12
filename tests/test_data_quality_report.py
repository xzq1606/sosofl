import json
import tempfile
import unittest
from pathlib import Path


class TestDataQualityReport(unittest.TestCase):
    def test_observe_warn_when_missing(self):
        import tools.data_quality_report as dq

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "observe"}, ensure_ascii=False), encoding="utf-8")
            rep = dq.build_report(str(out), str(cfg))
            self.assertEqual(str(rep.get("mode")), "observe")
            self.assertEqual(str(rep.get("status")), "WARN")
            self.assertTrue(bool(rep.get("ok", False)))
            self.assertFalse(bool(rep.get("suggested_actions") or []))

    def test_enforce_fail_and_suggests_actions(self):
        import tools.data_quality_report as dq

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "strategy_screening_report.json").write_text(json.dumps({"ts_ms": 1, "universe": ["A"], "per_symbol": {}}, ensure_ascii=False), encoding="utf-8")
            cfg = out / "cfg.json"
            cfg.write_text(
                json.dumps(
                    {"version": 1, "mode": "enforce", "constraints": {"min_symbols": 10}, "actions": {"fail_action": "ENFORCE_ONLY_REDUCE"}},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rep = dq.build_report(str(out), str(cfg))
            self.assertEqual(str(rep.get("mode")), "enforce")
            self.assertEqual(str(rep.get("status")), "FAIL")
            acts = rep.get("suggested_actions") or []
            self.assertTrue(any(isinstance(a, dict) and a.get("action") == "ENFORCE_ONLY_REDUCE" for a in acts))

