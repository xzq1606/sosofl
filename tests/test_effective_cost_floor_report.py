import json
import tempfile
import unittest
from pathlib import Path


class TestEffectiveCostFloorReport(unittest.TestCase):
    def test_build_report_uses_latest_cost_deviation(self):
        import tools.effective_cost_floor_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "cost_deviation_report.json").write_text(
                json.dumps(
                    {
                        "ts_ms": 123,
                        "observed": {"fee_bps": 4.0, "adverse_slippage_bps_mean": 2.5},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rep = r.build_report(str(out), cost_redline_cfg="configs/cost_deviation_redline_policy_live.json", execq_redline_cfg="configs/exec_quality_redline_policy_live.json")
            self.assertTrue(bool(rep.get("ok", False)))
            self.assertAlmostEqual(float(rep.get("effective_cost_floor_bps")), 6.5, places=6)

