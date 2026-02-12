import json
import tempfile
import unittest
from pathlib import Path


class TestPhaseEAnomalyClearTable(unittest.TestCase):
    def test_forced_filter(self):
        from tools.phase_e_anomaly_clear_table import build_report

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "risk_events.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"ts_ms": 1700000000000, "new_mode": "ONLY_REDUCE", "reason": "connectivity_failed:FORCED"}),
                        json.dumps({"ts_ms": 1700000001000, "new_mode": "ONLY_REDUCE", "reason": "ops_pause"}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            rep = build_report(str(root), days=9999.0, ignore_substrings=["FORCED"], ignore_exact=[])
            s = rep.get("summary") or {}
            self.assertEqual(int(s.get("only_reduce_real", 0)), 1)
            self.assertEqual(int(s.get("halt_real", 0)), 0)

