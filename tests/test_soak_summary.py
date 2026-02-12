import json
import tempfile
import time
import unittest
from pathlib import Path


class TestSoakSummary(unittest.TestCase):
    def test_ignores_forced_only_reduce_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            out_dir = Path(d)
            now_ms = int(time.time() * 1000)
            (out_dir / "reconciliation_report.jsonl").write_text(json.dumps({"ts_ms": now_ms, "severity": "OK"}) + "\n", encoding="utf-8")
            (out_dir / "risk_events.jsonl").write_text(
                json.dumps({"ts_ms": now_ms - 10_000, "new_mode": "ONLY_REDUCE", "reason": "connectivity_failed:FORCED"}) + "\n",
                encoding="utf-8",
            )

            from tools.soak_summary import generate_soak_summary

            cfg = {
                "window_hours": 1.0,
                "require_recon_severity": ["OK"],
                "max_only_reduce_events": 0,
                "disallow_halt": True,
            }
            out = generate_soak_summary(out_dir, cfg, "inline")
            self.assertEqual(out.get("status"), "PASS")
            self.assertEqual(out.get("risk", {}).get("only_reduce_events_raw"), 1)
            self.assertEqual(out.get("risk", {}).get("only_reduce_events_ignored"), 1)
            self.assertEqual(out.get("risk", {}).get("only_reduce_events"), 0)

    def test_counts_manual_only_reduce(self):
        with tempfile.TemporaryDirectory() as d:
            out_dir = Path(d)
            now_ms = int(time.time() * 1000)
            (out_dir / "reconciliation_report.jsonl").write_text(json.dumps({"ts_ms": now_ms, "severity": "OK"}) + "\n", encoding="utf-8")
            (out_dir / "risk_events.jsonl").write_text(
                json.dumps({"ts_ms": now_ms - 10_000, "new_mode": "ONLY_REDUCE", "reason": "ops_pause"}) + "\n",
                encoding="utf-8",
            )

            from tools.soak_summary import generate_soak_summary

            cfg = {
                "window_hours": 1.0,
                "require_recon_severity": ["OK"],
                "max_only_reduce_events": 0,
                "disallow_halt": True,
            }
            out = generate_soak_summary(out_dir, cfg, "inline")
            self.assertEqual(out.get("status"), "FAIL")
            reasons = " ".join([str(x) for x in (out.get("reasons") or [])])
            self.assertIn("only_reduce_events=", reasons)

