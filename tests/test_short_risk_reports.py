import json
import tempfile
import unittest
from pathlib import Path


class TestShortRiskReports(unittest.TestCase):
    def test_funding_risk_warn_when_missing(self):
        import tools.funding_risk_report as fr

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "observe"}, ensure_ascii=False), encoding="utf-8")
            rep = fr.build_report(str(out), str(cfg))
            self.assertEqual(str(rep.get("status")), "WARN")
            self.assertTrue(bool(rep.get("ok", False)))

    def test_liquidity_gate_warn_on_high_m5_slippage(self):
        import tools.liquidity_gate_report as lg

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "m5_exec_quality_report.json").write_text(json.dumps({"adverse_slippage_bps": {"p90": 999}}, ensure_ascii=False), encoding="utf-8")
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "observe", "constraints": {"slippage_p90_bps_cap": 20.0}}, ensure_ascii=False), encoding="utf-8")
            rep = lg.build_report(str(out), str(cfg))
            self.assertEqual(str(rep.get("status")), "WARN")

    def test_squeeze_risk_warn_when_no_symbols(self):
        import tools.squeeze_risk_report as sr

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "observe", "inputs": {"max_symbols": 0}}, ensure_ascii=False), encoding="utf-8")
            rep = sr.build_report(str(out), str(cfg))
            self.assertEqual(str(rep.get("status")), "WARN")
            self.assertTrue(bool(rep.get("ok", False)))

