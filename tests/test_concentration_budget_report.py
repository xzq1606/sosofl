import json
import tempfile
import unittest
from pathlib import Path


class TestConcentrationBudgetReport(unittest.TestCase):
    def test_enforce_fail_on_high_concentration(self):
        import tools.concentration_budget_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            plan = out / "execution_plan_latest.csv"
            plan.write_text("Symbol,Capital,Leverage\nBTCUSDT,100,1\nETHUSDT,10,1\n", encoding="utf-8")
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "enforce", "limits": {"max_single_symbol_share": 0.8, "min_symbols": 2}}, ensure_ascii=False), encoding="utf-8")
            rep = r.build_report(str(out), str(cfg))
            self.assertEqual(str(rep.get("status")), "FAIL")

    def test_observe_warn_when_missing_plan(self):
        import tools.concentration_budget_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "observe"}, ensure_ascii=False), encoding="utf-8")
            rep = r.build_report(str(out), str(cfg))
            self.assertEqual(str(rep.get("status")), "WARN")

