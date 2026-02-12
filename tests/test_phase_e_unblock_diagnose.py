import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


class TestPhaseEUnblockDiagnose(unittest.TestCase):
    def test_detects_ops_pause_and_only_reduce(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.phase_e_unblock_diagnose as diag

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now = diag._now_ms()

            _write_json(out / "healthcheck.json", {"ts_ms": now, "mode": "LIVE", "pause_entries": False, "severity": "OK"})
            _write_json(out / "ops_state.json", {"ts_ms": now - 10_000, "pause_entries": True})
            _write_json(out / "oms_state.json", {"ts_ms": now, "risk_mode": "ONLY_REDUCE", "pause_entries": True})

            _append_jsonl(out / "risk_events.jsonl", {"ts_ms": now - 9000, "new_mode": "ONLY_REDUCE", "reason": "ops_pause"})
            _append_jsonl(out / "executor_events.jsonl", {"ts_ms": now - 9000, "kind": "RISK_MODE_CHANGED", "new_mode": "ONLY_REDUCE", "reason": "ops_pause"})
            _append_jsonl(out / "alerts.jsonl", {"ts_ms": now - 11_000, "kind": "auto_remediate", "status": "PASS", "note": "pause_and_smoke"})

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                os.environ["OUTPUT_DIR"] = str(out)
                sys.argv = ["phase_e_unblock_diagnose.py", "--pretty"]
                buf = StringIO()
                with redirect_stdout(buf):
                    rc = diag.main()
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload.get("pause_entries"))
            blockers = (payload.get("blocking_summary") or {}).get("blockers") or []
            self.assertIn("ops_state.pause_entries=true", blockers)
            self.assertIn("oms_state.risk_mode=ONLY_REDUCE", blockers)
            inferred = (((payload.get("pause_sources") or {}).get("ops_state") or {}).get("inferred_actor")) or {}
            self.assertEqual(inferred.get("kind"), "auto_remediate")


if __name__ == "__main__":
    unittest.main()
