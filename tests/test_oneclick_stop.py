import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path


class TestOneclickStop(unittest.TestCase):
    def _write_jsonl(self, path: Path, rows: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    def test_stop_ready_pass(self):
        from tools.oneclick_stop import main as stop_main

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": now_ms, "pause_entries": False}), encoding="utf-8")
            (out / "decision_bundle.json").write_text(json.dumps({"ts_ms": now_ms, "decision": "GO"}), encoding="utf-8")

            plan = out / "execution_plan_20260101.csv"
            plan.write_text("Symbol,TargetNotional\nBTCUSDT,100\nETHUSDT,100\n", encoding="utf-8")
            (out / "execute_plan_result.json").write_text(
                json.dumps(
                    {
                        "ts_ms": now_ms,
                        "run_id": "run_001",
                        "plan_hash": "h",
                        "plan_path": str(plan).replace("\\", "/"),
                        "dry_run": False,
                        "results": [],
                    }
                ),
                encoding="utf-8",
            )

            self._write_jsonl(
                out / "executor_events.jsonl",
                [
                    {"ts_ms": now_ms, "run_id": "run_001", "kind": "STOP_CONFIRMED", "symbol": "BTCUSDT"},
                    {"ts_ms": now_ms, "run_id": "run_001", "kind": "STOP_CONFIRMED", "symbol": "ETHUSDT"},
                ],
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = int(stop_main(["--output-dir", str(out), "--window-minutes", "60"]))
            self.assertEqual(rc, 0)
            lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
            self.assertEqual(len(lines), 2)
            self.assertTrue(lines[0].startswith("STOP_READY"))
            self.assertTrue(lines[1].startswith("EVIDENCE conclude="))

    def test_stop_incompatible_fails(self):
        from tools.oneclick_stop import main as stop_main

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": now_ms, "pause_entries": False}), encoding="utf-8")

            plan = out / "execution_plan_20260101.csv"
            plan.write_text("Symbol,TargetNotional\nBTCUSDT,100\n", encoding="utf-8")
            (out / "execute_plan_result.json").write_text(
                json.dumps(
                    {
                        "ts_ms": now_ms,
                        "run_id": "run_001",
                        "plan_hash": "h",
                        "plan_path": str(plan).replace("\\", "/"),
                        "dry_run": False,
                        "results": [],
                    }
                ),
                encoding="utf-8",
            )
            self._write_jsonl(
                out / "executor_events.jsonl",
                [
                    {"ts_ms": now_ms, "run_id": "run_001", "kind": "STOP_CONFIRMED", "symbol": "BTCUSDT"},
                    {
                        "ts_ms": now_ms,
                        "run_id": "run_001",
                        "kind": "BINANCE_CALL_FAILED",
                        "error": "APIError(code=-4120): Algo Order API only supports reduceOnly=true",
                        "class": {"category": "STOP_ORDER_INCOMPATIBLE"},
                    },
                ],
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = int(stop_main(["--output-dir", str(out), "--window-minutes", "60"]))
            self.assertNotEqual(rc, 0)
            lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
            self.assertEqual(len(lines), 2)
            self.assertTrue(lines[0].startswith("STOP_NOT_READY"))
            self.assertTrue(lines[1].startswith("EVIDENCE conclude="))


if __name__ == "__main__":
    unittest.main()
