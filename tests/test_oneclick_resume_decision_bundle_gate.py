import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path


class TestOneclickResumeDecisionBundleGate(unittest.TestCase):
    def _write_jsonl(self, path: Path, rows: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    def test_resume_blocked_when_decision_bundle_not_go(self):
        from tools.oneclick_resume import main as resume_main

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": now_ms, "pause_entries": True}), encoding="utf-8")
            (out / "decision_bundle.json").write_text(
                json.dumps({"ts_ms": now_ms, "decision": "NO_GO", "action": "BLOCK", "freeze_change": False, "suggested_actions": []}, ensure_ascii=False),
                encoding="utf-8",
            )
            (out / "acceptance_state.json").write_text(json.dumps({"current_run_id": "run_001"}, ensure_ascii=False), encoding="utf-8")
            run_dir = out / "acceptance_runs" / "run_001"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "production_gate_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True}, ensure_ascii=False), encoding="utf-8")
            self._write_jsonl(
                out / "executor_events.jsonl",
                [{"ts_ms": now_ms, "kind": "BINANCE_PRIVATE_PROBE", "ok": True, "open_orders_ok": True, "positions_ok": True}],
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = int(resume_main(["--output-dir", str(out), "--format", "json"]))
            self.assertEqual(rc, 0)
            payload = json.loads(buf.getvalue())
            self.assertFalse(bool(payload.get("allowed", True)))
            blockers = payload.get("blockers", [])
            self.assertTrue(any(str(b).startswith("decision_bundle_block:") for b in blockers))

if __name__ == "__main__":
    unittest.main()
