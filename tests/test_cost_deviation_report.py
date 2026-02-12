import json
import tempfile
import unittest
from pathlib import Path


class TestCostDeviationReport(unittest.TestCase):
    def test_fee_bps_and_slippage(self):
        from tools.cost_deviation_report import write_cost_deviation_report

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            (out / "daily_attribution.json").write_text(json.dumps({"totals": {"fees": -0.4}}), encoding="utf-8")
            (out / "execute_plan_result.json").write_text(
                json.dumps({"results": [{"order_final": {"cumQuote": "1000"}}, {"order_final": {"cumQuote": "0"}}]}),
                encoding="utf-8",
            )
            (out / "m5_exec_quality_report.json").write_text(
                json.dumps({"counts": {"fills": 1}, "adverse_slippage_bps": {"mean": 3.0, "p90": 5.0}}),
                encoding="utf-8",
            )
            p = write_cost_deviation_report(str(out), date="2026-01-19")
            obj = json.loads(p.read_text(encoding="utf-8"))
            self.assertAlmostEqual(obj["observed"]["fee_bps"], 4.0, places=6)
            self.assertAlmostEqual(obj["observed"]["adverse_slippage_bps_mean"], 3.0, places=6)
            jl = out / "cost_deviation_events.jsonl"
            self.assertTrue(jl.exists())
            last = json.loads(jl.read_text(encoding="utf-8").strip().splitlines()[-1])
            self.assertAlmostEqual(float(last["observed"]["fee_bps"]), 4.0, places=6)


if __name__ == "__main__":
    unittest.main()
