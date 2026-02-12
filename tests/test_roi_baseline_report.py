import json
import sys
import tempfile
import unittest
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class TestRoiBaselineReport(unittest.TestCase):
    def test_build_report_contains_gate_and_cost(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.roi_baseline_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write_json(out / "acceptance_runs" / "20260101_000001_a" / "production_gate_report.json", {"ok": True, "profile": "p", "failed": []})
            _write_json(out / "daily_status.json", {"attribution": {"funding": -1.0, "fees": -0.1, "realized_pnl": 0.5, "net_income": -0.6}})
            pol = out / "risk_policy.json"
            _write_json(pol, {"limits": {"max_total_notional": 100.0}})
            _write_json(out / "healthcheck.json", {"policy_path": str(pol)})
            _write_json(out / "cost_deviation_report.json", {"observed": {"fee_bps": 1.0, "adverse_slippage_bps_p90": 2.0}})

            rep = r.build_report(str(out), gate_lookback=5, window_hours=1.0)
            self.assertIn("gate", rep)
            self.assertEqual(rep["gate"]["runs"], 1)
            self.assertIn("cost", rep)
            self.assertIsNotNone(rep["cost"]["funding_loss_bps_of_cap"])


if __name__ == "__main__":
    unittest.main()

