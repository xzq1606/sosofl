import json
import os
import subprocess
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


class TestPhaseGateSmoke(unittest.TestCase):
    def test_phase_gate_rollout_100_smoke(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now_ms = int(time.time() * 1000)
            start_ms = now_ms - int(7 * 3600 * 1000)
            _write_json(out / "m6_soak_start.json", {"ts_ms": start_ms})
            window_start_ms = now_ms - int(6.5 * 3600 * 1000)

            ts = window_start_ms + 1_000
            while ts <= now_ms - 1_000:
                _append_jsonl(out / "live_pnl_snapshot.jsonl", {"ts_ms": ts})
                ts += 60_000

            _append_jsonl(out / "reconciliation_report.jsonl", {"ts_ms": now_ms - 10_000, "severity": "OK"})

            _append_jsonl(
                out / "executor_events.jsonl",
                {
                    "ts_ms": now_ms - 10_000,
                    "kind": "TIME_SKEW_SAMPLE",
                    "exchange_skew_ms": 50,
                    "time_skew_warn_ms": 300,
                    "time_skew_only_reduce_ms": 600,
                    "time_skew_halt_ms": 1000,
                },
            )

            _write_json(
                out / "healthcheck.json",
                {
                    "ts_ms": now_ms,
                    "policy_hash": "x",
                    "pause_entries": True,
                    "mode": "LIVE",
                    "time": {"exchange_skew_ms": 50},
                },
            )

            _write_json(out / "execute_plan_result.json", {"results": [{"action": "MARKET_ADJUST"}]})
            _write_json(
                out / "m5_exec_quality_report.json",
                {
                    "ts_ms": now_ms,
                    "counts": {"orders": 1, "fills": 1, "cancels": 0},
                    "rates": {"fill_rate": 1.0, "cancel_rate": 0.0},
                    "adverse_slippage_bps": {"count": 1, "mean": 1.0, "p50": 1.0, "p90": 1.0, "max": 1.0},
                },
            )

            env = dict(os.environ)
            env["OUTPUT_DIR"] = str(out)
            env["ACCEPTANCE_PROFILE"] = "rollout_100"
            p = subprocess.run(
                [os.environ.get("PYTHON", "python"), "-m", "tools.phase_gate", "--output-dir", str(out), "--scale", "100"],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertEqual(p.returncode, 0, msg=p.stdout)
            self.assertTrue((out / "phase_gate_latest.json").exists())


if __name__ == "__main__":
    unittest.main()
