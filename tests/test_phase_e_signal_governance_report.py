import json
import tempfile
import time
import unittest
from pathlib import Path


class TestPhaseESignalGovernanceReport(unittest.TestCase):
    def test_governance_counts_and_streaks(self):
        import tools.phase_e_signal_governance_report as gov

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            base = int(time.time() * 1000)
            rows = [
                {
                    "ts_ms": base + 1000,
                    "decision": "GO",
                    "action": "CONTINUE",
                    "signals": {"execute_plan": {"ok": False, "category": "MISSING"}},
                },
                {
                    "ts_ms": base + 2000,
                    "decision": "NO_GO",
                    "action": "HOLD",
                    "signals": {"execute_plan": {"ok": False, "category": "MISSING"}},
                },
                {
                    "ts_ms": base + 5000,
                    "decision": "GO",
                    "action": "CONTINUE",
                    "signals": {"execute_plan": {"ok": True, "category": "OK"}},
                },
            ]
            (out / "decision_bundle_events.jsonl").write_text("\n".join(json.dumps(x) for x in rows) + "\n", encoding="utf-8")
            rep = gov.build_report(str(out), window_days=30)
            sig = (rep.get("signals") or {}).get("execute_plan") or {}
            self.assertEqual(sig.get("rows"), 3)
            self.assertEqual(sig.get("non_ok_rows"), 2)
            self.assertEqual(sig.get("ok_rows"), 1)
            self.assertEqual(sig.get("by_category", {}).get("MISSING"), 2)
            self.assertEqual(sig.get("by_category", {}).get("OK"), 1)
            self.assertEqual(sig.get("non_ok_streaks"), 1)
            self.assertEqual(sig.get("non_ok_total_sec"), 4)
