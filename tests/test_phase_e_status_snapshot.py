import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


class TestPhaseEStatusSnapshot(unittest.TestCase):
    def test_notional_trend_and_ops_pause(self):
        import tools.phase_e_status_snapshot as snap

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)

            env_path = out / "env.phase_e"
            env_path.write_text("MAX_TOTAL_NOTIONAL=5000\n", encoding="utf-8")

            (out / "ops_state.json").write_text(json.dumps({"ts_ms": snap._now_ms(), "pause_entries": True}) + "\n", encoding="utf-8")

            now_ms = snap._now_ms()
            pnl_rows = []
            for i in range(6):
                row = {
                    "ts_ms": now_ms - (60_000 * (5 - i)),
                    "account": {"total_notional": 1000 + i * 200, "positions_count": 2, "total_unrealized_pnl": 1.0},
                    "income_24h": {"net_income": 0.0},
                    "today_income": {"net_income": 0.0},
                }
                pnl_rows.append(row)
                _append_jsonl(
                    out / "live_pnl_snapshot.jsonl",
                    row,
                )

            trend = snap._compute_notional_trend(pnl_rows, start_ms=now_ms - 60 * 60 * 1000, max_total_notional=5000.0)
            self.assertIsInstance(trend, dict)
            self.assertAlmostEqual(trend.get("end_total_notional"), 2000.0)
            self.assertAlmostEqual(trend.get("end_notional_pct_of_max"), 40.0)

            argv0 = sys.argv[:]
            try:
                sys.argv = [
                    "phase_e_status_snapshot.py",
                    "--output-dir",
                    str(out),
                    "--window-minutes",
                    "60",
                    "--env-path",
                    str(env_path),
                ]
                rc = snap.main()
            finally:
                sys.argv = argv0

            self.assertEqual(rc, 0)

    def test_snapshot_retention_prunes(self):
        import tools.phase_e_status_snapshot as snap

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            snap_dir = out / "snapshots"
            snap_dir.mkdir(parents=True, exist_ok=True)

            now = snap._now_ms()
            keep_ts = now - 1_000
            old_ts = now - 10 * 24 * 3600 * 1000
            (snap_dir / f"status_snapshot_{keep_ts}.json").write_text("{}", encoding="utf-8")
            (snap_dir / f"status_snapshot_{old_ts}.json").write_text("{}", encoding="utf-8")

            res = snap._prune_snapshots_dir(snap_dir, keep_max=1, keep_days=1)
            self.assertEqual(res.get("deleted"), 1)
            self.assertTrue((snap_dir / f"status_snapshot_{keep_ts}.json").exists())
            self.assertFalse((snap_dir / f"status_snapshot_{old_ts}.json").exists())

    def test_risk_policy_fallback_for_notional(self):
        import tools.phase_e_status_snapshot as snap

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            env_path = out / "env.phase_e"
            rp_path = out / "risk_policy.json"
            rp_path.write_text(json.dumps({"limits": {"max_total_notional": 2000, "max_positions_count": 2}}), encoding="utf-8")
            env_path.write_text(f"RISK_POLICY_PATH={rp_path.as_posix()}\n", encoding="utf-8")

            now_ms = snap._now_ms()
            for i in range(2):
                row = {
                    "ts_ms": now_ms - (60_000 * (1 - i)),
                    "account": {"total_notional": 1000 + i * 0, "positions_count": 2},
                    "income_24h": {"net_income": 0.0},
                    "today_income": {"net_income": 0.0},
                }
                _append_jsonl(out / "live_pnl_snapshot.jsonl", row)

            argv0 = sys.argv[:]
            buf = StringIO()
            try:
                sys.argv = ["phase_e_status_snapshot.py", "--output-dir", str(out), "--window-minutes", "60", "--env-path", str(env_path)]
                with redirect_stdout(buf):
                    rc = snap.main()
            finally:
                sys.argv = argv0

            self.assertEqual(rc, 0)
            obj = json.loads(buf.getvalue().strip().splitlines()[-1])
            trend = obj.get("notional_trend") or {}
            self.assertAlmostEqual(float(trend.get("end_notional_pct_of_max")), 50.0)
            risk_limits = obj.get("risk_limits") or {}
            self.assertEqual(int(risk_limits.get("max_total_notional")), 2000)

    def test_snapshot_includes_redlines(self):
        import tools.phase_e_status_snapshot as snap

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            env_path = out / "env.phase_e"
            env_path.write_text("MAX_TOTAL_NOTIONAL=5000\n", encoding="utf-8")
            (out / "exec_quality_redline_report.json").write_text(json.dumps({"ts_ms": snap._now_ms(), "ok": True, "stats": {"timeout_order_rate": {"p90": 0.01}}}), encoding="utf-8")
            (out / "cost_deviation_redline_report.json").write_text(json.dumps({"ts_ms": snap._now_ms(), "ok": False, "stats": {"total_cost_bps": {"p90": 20.0}}}), encoding="utf-8")
            (out / "artifact_contracts_report.json").write_text(json.dumps({"ts_ms": snap._now_ms(), "ok": False, "failed": [{"name": "x"}]}), encoding="utf-8")

            argv0 = sys.argv[:]
            buf = StringIO()
            try:
                sys.argv = ["phase_e_status_snapshot.py", "--output-dir", str(out), "--window-minutes", "60", "--env-path", str(env_path)]
                with redirect_stdout(buf):
                    rc = snap.main()
            finally:
                sys.argv = argv0

            self.assertEqual(rc, 0)
            obj = json.loads(buf.getvalue().strip().splitlines()[-1])
            self.assertIn("exec_quality_redline", obj)
            self.assertIn("cost_deviation_redline", obj)
            self.assertTrue(bool((obj.get("exec_quality_redline") or {}).get("present")))
            self.assertTrue(bool((obj.get("artifact_contracts") or {}).get("present")))
