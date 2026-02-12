import json
import tempfile
import time
import unittest
from pathlib import Path


def _write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


class TestPhaseGateM9StopCoverage(unittest.TestCase):
    def test_m9_fails_when_missing_stop_coverage(self):
        from tools.phase_gate import _check_m9

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            plan = out / "execution_plan_20260129.csv"
            plan.write_text("Symbol,Capital,Leverage,Weight\nBTCUSDT,100,1,1\nETHUSDT,100,1,1\n", encoding="utf-8")

            _write_json(
                out / "healthcheck.json",
                {
                    "ts_ms": now_ms,
                    "policy_hash": "x",
                    "pause_entries": False,
                    "mode": "LIVE",
                    "time": {"exchange_skew_ms": 0},
                },
            )

            _write_json(
                out / "execute_plan_result.json",
                {
                    "ts_ms": now_ms,
                    "run_id": "r1",
                    "mode": "LIVE",
                    "dry_run": False,
                    "testnet": True,
                    "plan_path": plan.as_posix(),
                    "plan_hash": "h1",
                    "results": [],
                },
            )

            _append_jsonl(
                out / "executor_events.jsonl",
                {"ts_ms": now_ms - 5_000, "run_id": "r1", "kind": "STOP_PRESENT", "symbol": "BTCUSDT"},
            )

            ok, msg = _check_m9(out)
            self.assertFalse(ok)
            self.assertIn("m9_missing_stop_coverage", msg)

    def test_m9_passes_with_multiple_symbols(self):
        from tools.phase_gate import _check_m9

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            plan = out / "execution_plan_20260129.csv"
            plan.write_text(
                "Symbol,Capital,Leverage,Weight\nBTCUSDT,100,1,1\nETHUSDT,100,1,1\nXRPUSDT,100,1,1\n",
                encoding="utf-8",
            )

            _write_json(
                out / "healthcheck.json",
                {
                    "ts_ms": now_ms,
                    "policy_hash": "x",
                    "pause_entries": False,
                    "mode": "LIVE",
                    "time": {"exchange_skew_ms": 0},
                },
            )
            _write_json(
                out / "execute_plan_result.json",
                {
                    "ts_ms": now_ms,
                    "run_id": "r1",
                    "mode": "LIVE",
                    "dry_run": False,
                    "testnet": True,
                    "plan_path": plan.as_posix(),
                    "plan_hash": "h1",
                    "results": [],
                },
            )

            for sym in ["BTCUSDT", "ETHUSDT", "XRPUSDT"]:
                _append_jsonl(
                    out / "executor_events.jsonl",
                    {"ts_ms": now_ms - 5_000, "run_id": "r1", "kind": "STOP_PRESENT", "symbol": sym},
                )

            ok, msg = _check_m9(out)
            self.assertTrue(ok, msg=msg)

    def test_m9_ignores_stop_events_with_wrong_run_id(self):
        from tools.phase_gate import _check_m9

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            plan = out / "execution_plan_20260129.csv"
            plan.write_text("Symbol,Capital,Leverage,Weight\nBTCUSDT,100,1,1\n", encoding="utf-8")

            _write_json(
                out / "healthcheck.json",
                {
                    "ts_ms": now_ms,
                    "policy_hash": "x",
                    "pause_entries": False,
                    "mode": "LIVE",
                    "time": {"exchange_skew_ms": 0},
                },
            )
            _write_json(
                out / "execute_plan_result.json",
                {
                    "ts_ms": now_ms,
                    "run_id": "r1",
                    "mode": "LIVE",
                    "dry_run": False,
                    "testnet": True,
                    "plan_path": plan.as_posix(),
                    "plan_hash": "h1",
                    "results": [],
                },
            )

            _append_jsonl(
                out / "executor_events.jsonl",
                {"ts_ms": now_ms - 5_000, "run_id": "other", "kind": "STOP_PRESENT", "symbol": "BTCUSDT"},
            )

            ok, msg = _check_m9(out)
            self.assertFalse(ok)
            self.assertIn("m9_missing_stop_coverage", msg)

    def test_m9_ignores_stop_events_outside_time_window(self):
        from tools.phase_gate import _check_m9

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            plan = out / "execution_plan_20260129.csv"
            plan.write_text("Symbol,Capital,Leverage,Weight\nBTCUSDT,100,1,1\n", encoding="utf-8")

            _write_json(
                out / "healthcheck.json",
                {
                    "ts_ms": now_ms,
                    "policy_hash": "x",
                    "pause_entries": False,
                    "mode": "LIVE",
                    "time": {"exchange_skew_ms": 0},
                },
            )
            _write_json(
                out / "execute_plan_result.json",
                {
                    "ts_ms": now_ms,
                    "run_id": "r1",
                    "mode": "LIVE",
                    "dry_run": False,
                    "testnet": True,
                    "plan_path": plan.as_posix(),
                    "plan_hash": "h1",
                    "results": [],
                },
            )

            _append_jsonl(
                out / "executor_events.jsonl",
                {"ts_ms": now_ms - 16 * 60_000, "run_id": "r1", "kind": "STOP_PRESENT", "symbol": "BTCUSDT"},
            )

            ok, msg = _check_m9(out)
            self.assertFalse(ok)
            self.assertIn("m9_missing_stop_coverage", msg)

    def test_m9_fails_on_stop_confirm_failed(self):
        from tools.phase_gate import _check_m9

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            plan = out / "execution_plan_20260129.csv"
            plan.write_text("Symbol,Capital,Leverage,Weight\nBTCUSDT,100,1,1\n", encoding="utf-8")

            _write_json(
                out / "healthcheck.json",
                {
                    "ts_ms": now_ms,
                    "policy_hash": "x",
                    "pause_entries": False,
                    "mode": "LIVE",
                    "time": {"exchange_skew_ms": 0},
                },
            )
            _write_json(
                out / "execute_plan_result.json",
                {
                    "ts_ms": now_ms,
                    "run_id": "r1",
                    "mode": "LIVE",
                    "dry_run": False,
                    "testnet": True,
                    "plan_path": plan.as_posix(),
                    "plan_hash": "h1",
                    "results": [],
                },
            )

            _append_jsonl(
                out / "executor_events.jsonl",
                {"ts_ms": now_ms - 1_000, "run_id": "r1", "kind": "STOP_CONFIRM_FAILED", "symbol": "BTCUSDT"},
            )

            ok, msg = _check_m9(out)
            self.assertFalse(ok)
            self.assertIn("m9_stop_fatal", msg)

    def test_m9_passes_when_pause_entries_true(self):
        from tools.phase_gate import _check_m9

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            _write_json(out / "healthcheck.json", {"ts_ms": now_ms, "pause_entries": True, "mode": "LIVE", "time": {"exchange_skew_ms": 0}, "policy_hash": "x"})
            _write_json(out / "execute_plan_result.json", {"ts_ms": now_ms, "results": []})
            ok, msg = _check_m9(out)
            self.assertTrue(ok, msg=msg)

    def test_m9_stop_coverage_check_script_exits_nonzero_on_fail(self):
        import subprocess
        import os

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            plan = out / "execution_plan_20260129.csv"
            plan.write_text("Symbol,Capital,Leverage,Weight\nBTCUSDT,100,1,1\n", encoding="utf-8")
            _write_json(
                out / "healthcheck.json",
                {"ts_ms": now_ms, "policy_hash": "x", "pause_entries": False, "mode": "LIVE", "time": {"exchange_skew_ms": 0}},
            )
            _write_json(
                out / "execute_plan_result.json",
                {"ts_ms": now_ms, "run_id": "r1", "dry_run": False, "plan_path": plan.as_posix(), "plan_hash": "h1", "results": []},
            )

            env = dict(os.environ)
            env["OUTPUT_DIR"] = str(out)
            p = subprocess.run(
                [os.environ.get("PYTHON", "python"), "-m", "tools.m9_stop_coverage_check", "--output-dir", str(out)],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertNotEqual(p.returncode, 0, msg=p.stdout)


if __name__ == "__main__":
    unittest.main()
