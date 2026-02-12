import json
import tempfile
import unittest
from pathlib import Path


class TestJsonlBudgetReport(unittest.TestCase):
    def test_pass_when_missing(self):
        import tools.jsonl_budget_report as jb

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "observe", "inputs": {"warn_mb": 1, "fail_mb": 2}}, ensure_ascii=False), encoding="utf-8")
            rep = jb.build_report(str(out), str(cfg))
            self.assertTrue(bool(rep.get("ok")))
            self.assertEqual(str(rep.get("status")), "PASS")

