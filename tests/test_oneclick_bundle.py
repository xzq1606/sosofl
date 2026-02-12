import contextlib
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))


class TestOneclickBundle(unittest.TestCase):
    def _write_jsonl(self, path: Path, rows: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    def _write_minimal_ready_output_dir(self, out: Path, *, now_ms: int) -> None:
        (out / "healthcheck.json").write_text(
            json.dumps({"ts_ms": now_ms, "pause_entries": False, "mode": "LIVE_TESTNET"}, ensure_ascii=False),
            encoding="utf-8",
        )
        (out / "decision_bundle.json").write_text(json.dumps({"ts_ms": now_ms, "decision": "GO"}, ensure_ascii=False), encoding="utf-8")

        (out / "acceptance_state.json").write_text(json.dumps({"current_run_id": "run_001"}, ensure_ascii=False), encoding="utf-8")
        run_dir = out / "acceptance_runs" / "run_001"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "production_gate_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True}, ensure_ascii=False), encoding="utf-8")

        (out / "daily_reports").mkdir(parents=True, exist_ok=True)
        (out / "daily_reports" / "phase_e_auto_conclude_latest.json").write_text(
            json.dumps(
                {
                    "ts_ms": now_ms,
                    "status": "READY_TO_UPGRADE",
                    "evidence": {"production_gate": {"latest": {"report_path": str((run_dir / "production_gate_report.json").resolve()).replace("\\", "/")}}},
                    "reasons": [],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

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
                },
                ensure_ascii=False,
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
        self._write_jsonl(out / "live_pnl_snapshot.jsonl", [{"ts_ms": now_ms, "today_income": {"fees": 1.0}, "account": {"positions_count": 0}}])

    def test_bundle_go_outputs_three_lines(self):
        from tools.oneclick_bundle import main as bundle_main

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            self._write_minimal_ready_output_dir(out, now_ms=now_ms)

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = int(bundle_main(["--output-dir", str(out), "--format", "text"]))
            self.assertEqual(rc, 0)
            lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
            self.assertEqual(len(lines), 4)
            self.assertTrue(lines[0].startswith("GO action=UPGRADE_OK"))
            self.assertTrue(lines[1].startswith("EVIDENCE conclude="))
            self.assertTrue(lines[2].startswith("INTERNAL24H "))
            self.assertTrue(lines[3].startswith("NEXT "))

    def test_bundle_no_go_when_stop_incompatible(self):
        from tools.oneclick_bundle import main as bundle_main

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            self._write_minimal_ready_output_dir(out, now_ms=now_ms)
            self._write_jsonl(
                out / "executor_events.jsonl",
                [
                    {"ts_ms": now_ms, "run_id": "run_001", "kind": "STOP_CONFIRMED", "symbol": "BTCUSDT"},
                    {"ts_ms": now_ms, "run_id": "run_001", "kind": "STOP_CONFIRMED", "symbol": "ETHUSDT"},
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
                rc = int(bundle_main(["--output-dir", str(out), "--format", "text"]))
            self.assertEqual(rc, 0)
            lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
            self.assertEqual(len(lines), 4)
            self.assertTrue(lines[0].startswith("NO_GO action=FIX_STOP_CHAIN"))
            self.assertTrue(lines[1].startswith("EVIDENCE conclude="))
            self.assertTrue(lines[2].startswith("INTERNAL24H "))
            self.assertTrue(lines[3].startswith("NEXT "))

    def test_bundle_next_overridden_by_daily_backfill_advice(self):
        from tools.oneclick_bundle import main as bundle_main

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            self._write_minimal_ready_output_dir(out, now_ms=now_ms)
            (out / "phase_e_continuity_report.json").write_text(
                json.dumps(
                    {
                        "ts_ms": now_ms,
                        "ok": True,
                        "issues": [{"code": "daily_summary_stub_days", "status": "WARN", "detail": "stub_30d=2"}],
                        "suggested_actions": [
                            {"action": "RUN_DAILY_REPORTS_BACKFILL_REPORT", "reason": "daily_summary_stub_days", "detail": ["20260124", "20260123"]}
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = int(bundle_main(["--output-dir", str(out), "--format", "text"]))
            self.assertEqual(rc, 0)
            lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
            self.assertEqual(len(lines), 5)
            self.assertTrue(lines[3].startswith("CONTINUITY "))
            self.assertIn("daily_reports_backfill", lines[4])
            self.assertIn("--mode report", lines[4])
            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2), contextlib.redirect_stderr(io.StringIO()):
                rc2 = int(bundle_main(["--output-dir", str(out), "--format", "json"]))
            self.assertEqual(rc2, 0)
            obj = json.loads(buf2.getvalue())
            self.assertIn("next", obj)
            self.assertEqual(obj.get("next", {}).get("kind"), "daily_reports_backfill")
            self.assertEqual(obj.get("next", {}).get("source"), "continuity")
            self.assertIn("daily_reports_backfill", obj.get("next", {}).get("line", ""))
            self.assertEqual(obj.get("next", {}).get("params", {}).get("mode"), "report")


if __name__ == "__main__":
    unittest.main()
