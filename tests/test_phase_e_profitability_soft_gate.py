import json
import tempfile
import unittest
from pathlib import Path


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class TestPhaseEProfitabilitySoftGate(unittest.TestCase):
    def test_skip_when_insufficient_days(self):
        import sys
        import tools.phase_e_profitability_soft_gate as g

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write(out / "live_pnl_daily.csv", "date,net_income\n2026-01-01,1.0\n")
            argv0 = sys.argv[:]
            try:
                sys.argv = ["phase_e_profitability_soft_gate.py", "--output-dir", str(out), "--days", "3", "--alert-on-fail"]
                rc = g.main()
            finally:
                sys.argv = argv0
            self.assertEqual(rc, 0)
            rep = json.loads((out / "phase_e_profitability_soft_gate_report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep.get("status"), "SKIP")
            self.assertIsNone(rep.get("ok"))

    def test_fail_writes_warning_alert(self):
        import sys
        import tools.phase_e_profitability_soft_gate as g

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write(
                out / "live_pnl_daily.csv",
                "date,net_income\n2026-01-01,-1.0\n2026-01-02,0.0\n2026-01-03,0.0\n",
            )
            argv0 = sys.argv[:]
            try:
                sys.argv = [
                    "phase_e_profitability_soft_gate.py",
                    "--output-dir",
                    str(out),
                    "--days",
                    "3",
                    "--min-sum-net-income",
                    "0",
                    "--alert-on-fail",
                ]
                rc = g.main()
            finally:
                sys.argv = argv0
            self.assertEqual(rc, 0)
            rep = json.loads((out / "phase_e_profitability_soft_gate_report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep.get("status"), "FAIL")
            self.assertFalse(rep.get("ok"))
            alerts = (out / "alerts.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertTrue(any('"kind": "phase_e_profitability_soft_gate"' in ln for ln in alerts))

    def test_attribution_summary_when_daily_status_present(self):
        import sys
        import tools.phase_e_profitability_soft_gate as g

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write(
                out / "live_pnl_daily.csv",
                "date,net_income\n2026-01-01,0.0\n2026-01-02,0.0\n2026-01-03,0.0\n",
            )
            _write(
                out / "daily_status.json",
                json.dumps({"attribution": {"fees": -1.0, "funding": 2.0, "realized_pnl": 0.0, "net_income": 1.0}}),
            )
            argv0 = sys.argv[:]
            try:
                sys.argv = ["phase_e_profitability_soft_gate.py", "--output-dir", str(out), "--days", "3"]
                rc = g.main()
            finally:
                sys.argv = argv0

            self.assertEqual(rc, 0)
            rep = json.loads((out / "phase_e_profitability_soft_gate_report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep.get("status"), "PASS")
            self.assertIsInstance(rep.get("attribution", {}).get("summary"), dict)
