import json
import tempfile
import unittest
from pathlib import Path


class TestConcentrationPlanSizer(unittest.TestCase):
    def test_sizer_generates_sized_plan(self):
        import tools.concentration_plan_sizer as s

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "execution_plan_latest.csv").write_text("Symbol,Capital,Leverage\nBTCUSDT,100,1\nETHUSDT,10,1\n", encoding="utf-8")
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "enforce", "limits": {"max_single_symbol_share": 0.8, "min_symbols": 2}}, ensure_ascii=False), encoding="utf-8")
            rep = s.build_report(str(out), str(cfg), apply=False)
            self.assertIn(str(rep.get("status")), {"PASS", "WARN", "FAIL"})
            outs = rep.get("outputs") or {}
            self.assertTrue(Path(str(outs.get("sized_plan"))).exists())

