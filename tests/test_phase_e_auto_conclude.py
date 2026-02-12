import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


class TestPhaseEAutoConclude(unittest.TestCase):
    def test_ready_to_upgrade(self):
        import tools.phase_e_auto_conclude as ac

        with tempfile.TemporaryDirectory() as td:
            out = Path(td).resolve()
            now_ms = int(time.time() * 1000)

            for i in range(3):
                run = out / "acceptance_runs" / f"run_{i+1:03d}"
                _write_json(
                    run / "production_gate_report.json",
                    {"ts_ms": now_ms - (10_000 * (2 - i)), "ok": True, "failed": [], "profile": "rollout_300"},
                )

            _write_json(out / "execute_plan_result.json", {"ts_ms": now_ms, "dry_run": False})
            _write_json(out / "healthcheck.json", {"ts_ms": now_ms, "pause_entries": False})
            _write_json(
                out / "daily_reports" / "daily_summary_20260130.json",
                {"date": "20260130", "phase_e_upgrade_gate_summary": {"eligible_for_upgrade": True, "blocking_reasons": []}},
            )

            cfg = out / "cfg.json"
            _write_json(
                cfg,
                {
                    "lookback_hours": 24.0,
                    "keep_last": 400,
                    "min_consecutive_go": 2,
                    "require_execute_plan_confirm": True,
                    "max_execute_plan_age_sec": 999999,
                    "require_healthcheck_fresh": True,
                    "max_healthcheck_age_sec": 999999,
                    "require_pause_entries_false": True,
                    "require_m16_eligible_if_present": True,
                    "require_error_budget_not_frozen": False,
                    "require_capital_readiness_allow": False,
                    "require_pump_fade_gate_go": False,
                },
            )

            argv0 = sys.argv[:]
            env0 = dict(os.environ)
            try:
                os.environ["OUTPUT_DIR"] = out.as_posix()
                sys.argv = [
                    "phase_e_auto_conclude.py",
                    "--output-dir",
                    out.as_posix(),
                    "--cfg",
                    cfg.as_posix(),
                    "--write-latest",
                ]
                rc = ac.main()
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 0)
            latest = json.loads((out / "daily_reports" / "phase_e_auto_conclude_latest.json").read_text(encoding="utf-8"))
            self.assertEqual(latest.get("status"), "READY_TO_UPGRADE")
            self.assertEqual(latest.get("action"), "UPGRADE_OK")

    def test_hold_when_dry_run(self):
        import tools.phase_e_auto_conclude as ac

        with tempfile.TemporaryDirectory() as td:
            out = Path(td).resolve()
            now_ms = int(time.time() * 1000)

            for i in range(3):
                run = out / "acceptance_runs" / f"run_{i+1:03d}"
                _write_json(
                    run / "production_gate_report.json",
                    {"ts_ms": now_ms - (10_000 * (2 - i)), "ok": True, "failed": [], "profile": "rollout_300"},
                )

            _write_json(out / "execute_plan_result.json", {"ts_ms": now_ms, "dry_run": True})
            _write_json(out / "healthcheck.json", {"ts_ms": now_ms, "pause_entries": False})
            _write_json(
                out / "daily_reports" / "daily_summary_20260130.json",
                {"date": "20260130", "phase_e_upgrade_gate_summary": {"eligible_for_upgrade": True, "blocking_reasons": []}},
            )

            cfg = out / "cfg.json"
            _write_json(
                cfg,
                {
                    "lookback_hours": 24.0,
                    "keep_last": 400,
                    "min_consecutive_go": 2,
                    "require_execute_plan_confirm": True,
                    "max_execute_plan_age_sec": 999999,
                    "require_healthcheck_fresh": True,
                    "max_healthcheck_age_sec": 999999,
                    "require_pause_entries_false": True,
                    "require_m16_eligible_if_present": True,
                    "require_error_budget_not_frozen": False,
                    "require_capital_readiness_allow": False,
                    "require_pump_fade_gate_go": False,
                },
            )

            argv0 = sys.argv[:]
            env0 = dict(os.environ)
            try:
                os.environ["OUTPUT_DIR"] = out.as_posix()
                sys.argv = [
                    "phase_e_auto_conclude.py",
                    "--output-dir",
                    out.as_posix(),
                    "--cfg",
                    cfg.as_posix(),
                    "--write-latest",
                ]
                rc = ac.main()
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 2)
            latest = json.loads((out / "daily_reports" / "phase_e_auto_conclude_latest.json").read_text(encoding="utf-8"))
            self.assertEqual(latest.get("status"), "HOLD_UPGRADE")
            self.assertTrue(any("execute_plan_dry_run=true" in str(x) for x in (latest.get("reasons") or [])))

    def test_hold_when_error_budget_frozen(self):
        import tools.phase_e_auto_conclude as ac

        with tempfile.TemporaryDirectory() as td:
            out = Path(td).resolve()
            now_ms = int(time.time() * 1000)

            for i in range(3):
                run = out / "acceptance_runs" / f"run_{i+1:03d}"
                _write_json(
                    run / "production_gate_report.json",
                    {"ts_ms": now_ms - (10_000 * (2 - i)), "ok": True, "failed": [], "profile": "rollout_300"},
                )

            _write_json(out / "execute_plan_result.json", {"ts_ms": now_ms, "dry_run": False})
            _write_json(out / "healthcheck.json", {"ts_ms": now_ms, "pause_entries": False})
            _write_json(out / "error_budget_report.json", {"ts_ms": now_ms, "freeze_change": True})
            _write_json(
                out / "daily_reports" / "daily_summary_20260130.json",
                {"date": "20260130", "phase_e_upgrade_gate_summary": {"eligible_for_upgrade": True, "blocking_reasons": []}},
            )

            cfg = out / "cfg.json"
            _write_json(
                cfg,
                {
                    "lookback_hours": 24.0,
                    "keep_last": 400,
                    "min_consecutive_go": 2,
                    "require_execute_plan_confirm": True,
                    "max_execute_plan_age_sec": 999999,
                    "require_healthcheck_fresh": True,
                    "max_healthcheck_age_sec": 999999,
                    "require_pause_entries_false": True,
                    "require_m16_eligible_if_present": True,
                    "require_error_budget_not_frozen": True,
                    "error_budget_report_path": "error_budget_report.json",
                    "max_error_budget_age_sec": 999999,
                    "require_capital_readiness_allow": False,
                    "require_pump_fade_gate_go": False,
                },
            )

            argv0 = sys.argv[:]
            env0 = dict(os.environ)
            try:
                os.environ["OUTPUT_DIR"] = out.as_posix()
                sys.argv = [
                    "phase_e_auto_conclude.py",
                    "--output-dir",
                    out.as_posix(),
                    "--cfg",
                    cfg.as_posix(),
                    "--write-latest",
                ]
                rc = ac.main()
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 2)
            latest = json.loads((out / "daily_reports" / "phase_e_auto_conclude_latest.json").read_text(encoding="utf-8"))
            self.assertEqual(latest.get("status"), "HOLD_UPGRADE")
            self.assertTrue(any("error_budget_freeze_change=true" in str(x) for x in (latest.get("reasons") or [])))

    def test_hold_when_capital_readiness_block(self):
        import tools.phase_e_auto_conclude as ac

        with tempfile.TemporaryDirectory() as td:
            out = Path(td).resolve()
            now_ms = int(time.time() * 1000)

            for i in range(3):
                run = out / "acceptance_runs" / f"run_{i+1:03d}"
                _write_json(
                    run / "production_gate_report.json",
                    {"ts_ms": now_ms - (10_000 * (2 - i)), "ok": True, "failed": [], "profile": "rollout_300"},
                )

            _write_json(out / "execute_plan_result.json", {"ts_ms": now_ms, "dry_run": False})
            _write_json(out / "healthcheck.json", {"ts_ms": now_ms, "pause_entries": False})
            _write_json(out / "capital_readiness_report.json", {"ts_ms": now_ms, "decision": "BLOCK"})
            _write_json(
                out / "daily_reports" / "daily_summary_20260130.json",
                {"date": "20260130", "phase_e_upgrade_gate_summary": {"eligible_for_upgrade": True, "blocking_reasons": []}},
            )

            cfg = out / "cfg.json"
            _write_json(
                cfg,
                {
                    "lookback_hours": 24.0,
                    "keep_last": 400,
                    "min_consecutive_go": 2,
                    "require_execute_plan_confirm": True,
                    "max_execute_plan_age_sec": 999999,
                    "require_healthcheck_fresh": True,
                    "max_healthcheck_age_sec": 999999,
                    "require_pause_entries_false": True,
                    "require_m16_eligible_if_present": True,
                    "require_error_budget_not_frozen": False,
                    "require_capital_readiness_allow": True,
                    "capital_readiness_report_path": "capital_readiness_report.json",
                    "max_capital_readiness_age_sec": 999999,
                    "require_pump_fade_gate_go": False,
                },
            )

            argv0 = sys.argv[:]
            env0 = dict(os.environ)
            try:
                os.environ["OUTPUT_DIR"] = out.as_posix()
                sys.argv = [
                    "phase_e_auto_conclude.py",
                    "--output-dir",
                    out.as_posix(),
                    "--cfg",
                    cfg.as_posix(),
                    "--write-latest",
                ]
                rc = ac.main()
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 2)
            latest = json.loads((out / "daily_reports" / "phase_e_auto_conclude_latest.json").read_text(encoding="utf-8"))
            self.assertEqual(latest.get("status"), "HOLD_UPGRADE")
            self.assertTrue(any("capital_readiness_block" in str(x) for x in (latest.get("reasons") or [])))

    def test_hold_when_pump_fade_tier_below_go(self):
        import tools.phase_e_auto_conclude as ac

        with tempfile.TemporaryDirectory() as td:
            out = Path(td).resolve()
            now_ms = int(time.time() * 1000)

            for i in range(3):
                run = out / "acceptance_runs" / f"run_{i+1:03d}"
                _write_json(
                    run / "production_gate_report.json",
                    {"ts_ms": now_ms - (10_000 * (2 - i)), "ok": True, "failed": [], "profile": "rollout_300"},
                )

            _write_json(out / "execute_plan_result.json", {"ts_ms": now_ms, "dry_run": False})
            _write_json(out / "healthcheck.json", {"ts_ms": now_ms, "pause_entries": False})
            _write_json(out / "pump_fade_gate_report.json", {"ts_ms": now_ms, "ok": True, "tier": "CAUTION"})
            _write_json(
                out / "daily_reports" / "daily_summary_20260130.json",
                {"date": "20260130", "phase_e_upgrade_gate_summary": {"eligible_for_upgrade": True, "blocking_reasons": []}},
            )

            cfg = out / "cfg.json"
            _write_json(
                cfg,
                {
                    "lookback_hours": 24.0,
                    "keep_last": 400,
                    "min_consecutive_go": 2,
                    "require_execute_plan_confirm": True,
                    "max_execute_plan_age_sec": 999999,
                    "require_healthcheck_fresh": True,
                    "max_healthcheck_age_sec": 999999,
                    "require_pause_entries_false": True,
                    "require_m16_eligible_if_present": True,
                    "require_error_budget_not_frozen": False,
                    "require_capital_readiness_allow": False,
                    "require_pump_fade_gate_go": True,
                    "pump_fade_gate_report_path": "pump_fade_gate_report.json",
                    "min_pump_fade_tier": "GO",
                    "max_pump_fade_gate_age_sec": 999999,
                },
            )

            argv0 = sys.argv[:]
            env0 = dict(os.environ)
            try:
                os.environ["OUTPUT_DIR"] = out.as_posix()
                sys.argv = [
                    "phase_e_auto_conclude.py",
                    "--output-dir",
                    out.as_posix(),
                    "--cfg",
                    cfg.as_posix(),
                    "--write-latest",
                ]
                rc = ac.main()
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 2)
            latest = json.loads((out / "daily_reports" / "phase_e_auto_conclude_latest.json").read_text(encoding="utf-8"))
            self.assertEqual(latest.get("status"), "HOLD_UPGRADE")
            self.assertTrue(any("pump_fade_gate_tier=" in str(x) for x in (latest.get("reasons") or [])))
