import json
import tempfile
import time
import unittest
from pathlib import Path


def _write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class TestM9MultiSymbolRehearsal(unittest.TestCase):
    def test_rehearsal_runs_and_passes_when_plan_single_symbol(self):
        from tools.m9_multi_symbol_rehearsal import run_rehearsal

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

            rep = run_rehearsal(str(out), symbols=["ETHUSDT", "XRPUSDT"], min_symbols=3, include_negative=True)
            self.assertEqual(rep.get("status"), "DONE")
            self.assertTrue(rep.get("ok"), msg=rep.get("msg"))
            self.assertIn("report_path", rep)
            self.assertTrue(Path(rep["report_path"]).exists())
            self.assertIn("negative", rep)
            self.assertFalse(rep["negative"]["wrong_run_id_ok"])

    def test_rehearsal_skips_when_plan_already_multi_symbol(self):
        from tools.m9_multi_symbol_rehearsal import run_rehearsal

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
                {"ts_ms": now_ms, "policy_hash": "x", "pause_entries": False, "mode": "LIVE", "time": {"exchange_skew_ms": 0}},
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

            rep = run_rehearsal(str(out), symbols=["BNBUSDT"], min_symbols=3, include_negative=True)
            self.assertEqual(rep.get("status"), "SKIP")
            self.assertIsNone(rep.get("ok"))

    def test_rehearsal_warns_when_plan_path_missing(self):
        from tools.m9_multi_symbol_rehearsal import run_rehearsal

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            now_ms = int(time.time() * 1000)
            _write_json(
                out / "execute_plan_result.json",
                {
                    "ts_ms": now_ms,
                    "run_id": "r1",
                    "mode": "LIVE",
                    "dry_run": False,
                    "testnet": True,
                    "plan_hash": "h1",
                    "results": [],
                },
            )
            _write_json(
                out / "healthcheck.json",
                {"ts_ms": now_ms, "policy_hash": "x", "pause_entries": False, "mode": "LIVE", "time": {"exchange_skew_ms": 0}},
            )

            rep = run_rehearsal(str(out), symbols=["BTCUSDT", "ETHUSDT", "XRPUSDT"], min_symbols=3, include_negative=False)
            self.assertEqual(rep.get("status"), "DONE")
            self.assertTrue(rep.get("ok"), msg=rep.get("msg"))
            self.assertIn("warnings", rep)
            self.assertIn("plan_path_missing_in_execute_plan_result", rep["warnings"])

    def test_rehearsal_fails_when_no_execute_plan_result(self):
        from tools.m9_multi_symbol_rehearsal import run_rehearsal

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            rep = run_rehearsal(str(out), symbols=["BTCUSDT", "ETHUSDT"], min_symbols=3, include_negative=True)
            self.assertEqual(rep.get("status"), "FAIL")
            self.assertFalse(rep.get("ok"))
            self.assertTrue(Path(rep.get("report_path", "")).exists())
