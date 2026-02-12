import json
import tempfile
import unittest
from pathlib import Path


class TestCapacitySensitivityReport(unittest.TestCase):
    def test_capacity_sensitivity_warn_on_predicted_cost(self):
        import tools.capacity_sensitivity_report as cap

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "effective_cost_floor_report.json").write_text(
                json.dumps({"ts_ms": 1, "effective_cost_floor_bps": 8.0, "thresholds": {"warn_bps": 8.0, "critical_bps": 12.0}, "sizing": {"min_mult": 0.25}}, ensure_ascii=False),
                encoding="utf-8",
            )
            (out / "risk_budget_report.json").write_text(
                json.dumps({"ts_ms": 1, "limits": {"max_total_notional": 10000.0}, "metrics": {"total_notional": 2000.0, "total_notional_utilization": 0.2}}, ensure_ascii=False),
                encoding="utf-8",
            )
            (out / "m14_profitability_report.json").write_text(
                json.dumps({"ts_ms": 1, "days_covered": 10, "sum_net_income": 1.0, "income": {"funding_sum_usdt": -0.1}}, ensure_ascii=False),
                encoding="utf-8",
            )
            cfg = out / "cap.json"
            cfg.write_text(
                json.dumps({"mode": "observe", "limits": {"cost_scale_alpha": 0.5, "target_utils": [1.0], "min_size_mult_at_target": 0.1}}, ensure_ascii=False),
                encoding="utf-8",
            )
            rep = cap.build_report(str(out), str(cfg))
            self.assertTrue(rep.get("ok"))
            self.assertTrue((rep.get("worst_case") or {}).get("predicted_floor_bps") is not None)
            self.assertTrue(len(rep.get("scenarios") or []) >= 1)

