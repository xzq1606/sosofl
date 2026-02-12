import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path


class TestOneclickStatus(unittest.TestCase):
    def _run_status_json(self, out_dir: Path) -> dict:
        from tools.oneclick_status import main

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["--output-dir", str(out_dir), "--format", "json"])
        self.assertEqual(rc, 0)
        return json.loads(buf.getvalue())

    def test_production_gate_falls_back_when_current_run_missing_report(self):
        with tempfile.TemporaryDirectory() as d:
            out_dir = Path(d)
            (out_dir / "acceptance_runs").mkdir(parents=True, exist_ok=True)
            (out_dir / "daily_reports").mkdir(parents=True, exist_ok=True)
            (out_dir / "healthcheck.json").write_text(json.dumps({"mode": "LIVE", "pause_entries": False}), encoding="utf-8")
            (out_dir / "daily_reports" / "phase_e_auto_conclude_latest.json").write_text(json.dumps({"status": "READY"}), encoding="utf-8")
            (out_dir / "acceptance_state.json").write_text(json.dumps({"current_run_id": "r_new"}), encoding="utf-8")
            (out_dir / "acceptance_runs" / "r_new").mkdir(parents=True, exist_ok=True)
            (out_dir / "acceptance_runs" / "r_old").mkdir(parents=True, exist_ok=True)
            (out_dir / "acceptance_runs" / "r_old" / "production_gate_report.json").write_text(
                json.dumps({"ts_ms": 1700000000000, "ok": True, "profile": "rollout_300_canary", "failed": []}, ensure_ascii=False),
                encoding="utf-8",
            )

            payload = self._run_status_json(out_dir)
            st = payload.get("status", {})
            ev = payload.get("evidence", {})
            pg = ev.get("production_gate", {})

            self.assertEqual(st.get("run_id"), "r_new")
            self.assertEqual(st.get("gate_run_id"), "r_old")
            self.assertTrue(bool(st.get("gate_ok")))
            self.assertEqual(pg.get("run_id"), "r_old")
            self.assertEqual(pg.get("ts_ms"), 1700000000000)

    def test_capital_readiness_unlock_countdown_present_when_internal_last_ts_available(self):
        with tempfile.TemporaryDirectory() as d:
            out_dir = Path(d)
            (out_dir / "acceptance_runs" / "r0").mkdir(parents=True, exist_ok=True)
            (out_dir / "daily_reports").mkdir(parents=True, exist_ok=True)
            (out_dir / "healthcheck.json").write_text(json.dumps({"mode": "LIVE", "pause_entries": False}), encoding="utf-8")
            (out_dir / "daily_reports" / "phase_e_auto_conclude_latest.json").write_text(json.dumps({"status": "READY"}), encoding="utf-8")
            (out_dir / "acceptance_state.json").write_text(json.dumps({"current_run_id": "r0"}), encoding="utf-8")
            (out_dir / "acceptance_runs" / "r0" / "production_gate_report.json").write_text(
                json.dumps({"ts_ms": 1700000000000, "ok": True, "profile": "rollout_300_canary", "failed": []}, ensure_ascii=False),
                encoding="utf-8",
            )

            cap = {
                "ts_ms": 1700000000001,
                "decision": "BLOCK",
                "inputs": {"window_hours": 24.0, "internal_only_reduce_events_cap": 5},
                "risk": {"internal_only_reduce_events": 6, "internal_only_reduce_last_ts_ms": 1700000000000},
            }
            (out_dir / "capital_readiness_report.json").write_text(json.dumps(cap, ensure_ascii=False), encoding="utf-8")

            payload = self._run_status_json(out_dir)
            cap_ev = payload.get("evidence", {}).get("capital_readiness", {})
            cd = cap_ev.get("unlock_countdown", {})

            self.assertEqual(cap_ev.get("decision"), "BLOCK")
            self.assertTrue(bool(cd.get("present")))
            self.assertEqual(cd.get("internal"), 6)
            self.assertEqual(cd.get("cap"), 5)
            self.assertEqual(cd.get("need_drop"), 1)
            self.assertIsInstance(cd.get("unlock_in_sec"), int)


if __name__ == "__main__":
    raise SystemExit(unittest.main())

