import json
import tempfile
import unittest
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class TestM18BToCGate(unittest.TestCase):
    def test_m18_uses_existing_m17_report_and_skips_m9_m14(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write_json(
                out / "m17_a_to_b_gate_report.json",
                {
                    "ok": True,
                    "checks": {
                        "alerts": {"stats": {"critical": 0, "total": 1}},
                        "risk_events": {"stats": {"halt_transitions": 0, "only_reduce_transitions": 0, "total": 0}},
                        "executor_events": {"stats": {"span_minutes": 3000, "count": 10, "age_minutes": 1.0}},
                    },
                    "reasons": [],
                },
            )
            cfg = out / "m18.json"
            _write_json(
                cfg,
                {
                    "window": {"mode": "rolling", "window_hours": 48},
                    "require_executor_span_minutes": 2880,
                    "m17": {"enabled": True, "use_existing_report_only": True},
                    "alerts": {"critical_alerts_cap": 0},
                    "risk_events": {"halt_cap": 0},
                    "m9_execution": {"enabled": False},
                    "m14_profitability": {"enabled": False},
                },
            )

            from tools.m18_b_to_c_gate import _read_json, main
            import sys

            argv0 = sys.argv[:]
            try:
                sys.argv = ["m18_b_to_c_gate.py", "--output-dir", str(out), "--cfg", str(cfg), "--date", "20260126"]
                rc = main()
            finally:
                sys.argv = argv0

            self.assertEqual(rc, 0)
            rep = _read_json(out / "m18_b_to_c_gate_report.json")
            self.assertTrue(rep.get("ok"))
            checks = rep.get("checks", {})
            self.assertTrue(isinstance(checks, dict))
            self.assertTrue("m9_execution" not in checks)
            self.assertTrue("m14_profitability" not in checks)

    def test_m18_go_minimal(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write_json(
                out / "m17_a_to_b_gate_report.json",
                {
                    "ok": True,
                    "checks": {
                        "alerts": {"stats": {"critical": 0, "total": 0}},
                        "risk_events": {"stats": {"halt_transitions": 0, "only_reduce_transitions": 0, "total": 0}},
                        "executor_events": {"stats": {"span_minutes": 2880.0, "count": 10, "age_minutes": 1.0}},
                    },
                    "reasons": [],
                },
            )
            cfg = out / "m18.json"
            _write_json(
                cfg,
                {
                    "window": {"mode": "rolling", "window_hours": 48},
                    "require_executor_span_minutes": 2880,
                    "m17": {"enabled": True, "use_existing_report_only": True},
                    "alerts": {"critical_alerts_cap": 0},
                    "risk_events": {"halt_cap": 0},
                    "m9_execution": {"enabled": False},
                    "m14_profitability": {"enabled": False},
                },
            )

            from tools.m18_b_to_c_gate import _read_json, main
            import sys

            argv0 = sys.argv[:]
            try:
                sys.argv = ["m18_b_to_c_gate.py", "--output-dir", str(out), "--cfg", str(cfg), "--date", "20260126"]
                rc = main()
            finally:
                sys.argv = argv0

            self.assertEqual(rc, 0)
            rep = _read_json(out / "m18_b_to_c_gate_report.json")
            self.assertTrue(rep.get("ok"))

    def test_m18_span_slack_allows_small_gap(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write_json(
                out / "m17_a_to_b_gate_report.json",
                {
                    "ok": True,
                    "checks": {
                        "alerts": {"stats": {"critical": 0, "total": 0}},
                        "risk_events": {"stats": {"halt_transitions": 0, "only_reduce_transitions": 0, "total": 0}},
                        "executor_events": {"stats": {"span_minutes": 2879.2, "count": 10, "age_minutes": 1.0}},
                    },
                    "reasons": [],
                },
            )
            cfg = out / "m18.json"
            _write_json(
                cfg,
                {
                    "window": {"mode": "rolling", "window_hours": 48},
                    "require_executor_span_minutes": 2880,
                    "executor_span_slack_minutes": 2,
                    "m17": {"enabled": True, "use_existing_report_only": True},
                    "alerts": {"critical_alerts_cap": 0},
                    "risk_events": {"halt_cap": 0},
                    "m9_execution": {"enabled": False},
                    "m14_profitability": {"enabled": False},
                },
            )

            from tools.m18_b_to_c_gate import _read_json, main
            import sys

            argv0 = sys.argv[:]
            try:
                sys.argv = ["m18_b_to_c_gate.py", "--output-dir", str(out), "--cfg", str(cfg), "--date", "20260126"]
                rc = main()
            finally:
                sys.argv = argv0

            self.assertEqual(rc, 0)
            rep = _read_json(out / "m18_b_to_c_gate_report.json")
            self.assertTrue(rep.get("ok"))
