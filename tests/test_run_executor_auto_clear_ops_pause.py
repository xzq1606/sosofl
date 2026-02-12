import json
import tempfile
import time
import unittest
from pathlib import Path


class TestRunExecutorAutoClearOpsPause(unittest.TestCase):
    def _append_jsonl(self, path: Path, obj: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")

    def test_auto_clear_dependency_pause(self):
        import run_executor as rex

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            (out / "ops_state.json").write_text(
                json.dumps({"pause_entries": True, "reason": "connectivity_failed", "ts_ms": now_ms - 60_000}, ensure_ascii=False, indent=2)
                + "\n",
                encoding="utf-8",
            )
            evp = out / "executor_events.jsonl"
            for i in range(3):
                self._append_jsonl(evp, {"ts_ms": now_ms - 10_000 + i * 1000, "kind": "BINANCE_CONNECTIVITY", "ok": True})
                self._append_jsonl(evp, {"ts_ms": now_ms - 9_500 + i * 1000, "kind": "BINANCE_PRIVATE_PROBE", "ok": True})

            paused, reason = rex._auto_clear_ops_pause_if_stable(
                str(out).replace("\\", "/"), now_ms=now_ms, pause_entries=True, ops_pause_reason="connectivity_failed"
            )
            self.assertEqual(paused, False)
            self.assertIsNone(reason)

            state = json.loads((out / "ops_state.json").read_text(encoding="utf-8"))
            self.assertEqual(bool(state.get("pause_entries", True)), False)
            self.assertTrue(str(state.get("last_reason", "") or "").startswith("auto_clear:"))

            alerts = (out / "alerts.jsonl").read_text(encoding="utf-8")
            self.assertIn("ops_pause_auto_cleared", alerts)

    def test_no_auto_clear_for_internal_reason(self):
        import run_executor as rex

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            (out / "ops_state.json").write_text(
                json.dumps({"pause_entries": True, "reason": "execute_plan_missing_stop", "ts_ms": now_ms - 60_000}, ensure_ascii=False, indent=2)
                + "\n",
                encoding="utf-8",
            )
            evp = out / "executor_events.jsonl"
            for i in range(3):
                self._append_jsonl(evp, {"ts_ms": now_ms - 10_000 + i * 1000, "kind": "BINANCE_CONNECTIVITY", "ok": True})
                self._append_jsonl(evp, {"ts_ms": now_ms - 9_500 + i * 1000, "kind": "BINANCE_PRIVATE_PROBE", "ok": True})

            paused, reason = rex._auto_clear_ops_pause_if_stable(
                str(out).replace("\\", "/"), now_ms=now_ms, pause_entries=True, ops_pause_reason="execute_plan_missing_stop"
            )
            self.assertEqual(paused, True)
            self.assertEqual(reason, "execute_plan_missing_stop")

