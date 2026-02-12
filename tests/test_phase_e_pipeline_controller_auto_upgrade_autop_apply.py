import json
import os
import tempfile
import unittest
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


class TestPhaseEPipelineControllerAutoUpgradeAutoApply(unittest.TestCase):
    def test_auto_upgrade_applies_without_apply_flag(self):
        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as td:
            out = Path(td).resolve()
            now_ms = 1_700_000_000_000
            _write_json(out / "healthcheck.json", {"ts_ms": now_ms})
            (out / "execution_plan_latest.txt").write_text("x", encoding="utf-8")
            _write_json(out / "error_budget_report.json", {"ts_ms": now_ms, "freeze_change": False})
            _write_json(out / "capital_readiness_report.json", {"ts_ms": now_ms, "ok": True, "decision": "ALLOW_SMALL"})

            calls = []

            def _stub_run(module_name: str, argv: list[str]) -> int:
                calls.append((module_name, list(argv)))
                return 0

            old_run = ctl._run_module_main
            env0 = dict(os.environ)
            try:
                ctl._run_module_main = _stub_run
                os.environ["PHASEE_AUTO_APPLY_UPGRADE"] = "1"
                policy = {
                    "version": 1,
                    "default_stage": "LIVE",
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": False},
                    "refresh": {"enabled": False, "publish": False},
                    "gates": {"alpha_canary": {"enabled": False}},
                    "contracts": {"enabled": False},
                    "guardrails": {"enabled": False},
                    "actions": {"apply_upgrade": True, "auto_apply_upgrade": True, "pause_entries_on_no_go": False, "apply_rollback": False},
                    "upgrade": {"enabled": True, "required_consecutive": 1, "max_age_sec": 999999, "require_capital_readiness_decisions": ["ALLOW_SMALL"]},
                    "budgets": {"freeze": {"block_upgrade_on_freeze": True}},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
            finally:
                ctl._run_module_main = old_run
                os.environ.clear()
                os.environ.update(env0)

            self.assertIsInstance(rep, dict)
            au = [c for c in calls if c[0] == "tools.phase_e_auto_upgrade"]
            self.assertEqual(len(au), 1)
            argv = au[0][1]
            self.assertTrue(isinstance(argv, list))
            self.assertNotIn("--dry-run", argv)
            steps = rep.get("steps", [])
            auto_steps = [s for s in steps if isinstance(s, dict) and s.get("step") == "auto_upgrade"]
            self.assertTrue(auto_steps)
            self.assertTrue(bool(auto_steps[-1].get("applied")))

    def test_disable_auto_apply_upgrade_forces_dry_run(self):
        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as td:
            out = Path(td).resolve()
            now_ms = 1_700_000_000_000
            _write_json(out / "healthcheck.json", {"ts_ms": now_ms})
            (out / "execution_plan_latest.txt").write_text("x", encoding="utf-8")
            _write_json(out / "error_budget_report.json", {"ts_ms": now_ms, "freeze_change": False})
            _write_json(out / "capital_readiness_report.json", {"ts_ms": now_ms, "ok": True, "decision": "ALLOW_SMALL"})

            calls = []

            def _stub_run(module_name: str, argv: list[str]) -> int:
                calls.append((module_name, list(argv)))
                return 0

            old_run = ctl._run_module_main
            env0 = dict(os.environ)
            try:
                ctl._run_module_main = _stub_run
                os.environ["PHASEE_AUTO_APPLY_UPGRADE"] = "1"
                os.environ["PHASEE_DISABLE_AUTO_APPLY_UPGRADE"] = "1"
                policy = {
                    "version": 1,
                    "default_stage": "LIVE",
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": False},
                    "refresh": {"enabled": False, "publish": False},
                    "gates": {"alpha_canary": {"enabled": False}},
                    "contracts": {"enabled": False},
                    "guardrails": {"enabled": False},
                    "actions": {"apply_upgrade": True, "auto_apply_upgrade": True, "pause_entries_on_no_go": False, "apply_rollback": False},
                    "upgrade": {"enabled": True, "required_consecutive": 1, "max_age_sec": 999999, "require_capital_readiness_decisions": ["ALLOW_SMALL"]},
                    "budgets": {"freeze": {"block_upgrade_on_freeze": True}},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
            finally:
                ctl._run_module_main = old_run
                os.environ.clear()
                os.environ.update(env0)

            self.assertIsInstance(rep, dict)
            au = [c for c in calls if c[0] == "tools.phase_e_auto_upgrade"]
            self.assertEqual(len(au), 1)
            argv = au[0][1]
            self.assertIn("--dry-run", argv)
            steps = rep.get("steps", [])
            auto_steps = [s for s in steps if isinstance(s, dict) and s.get("step") == "auto_upgrade"]
            self.assertTrue(auto_steps)
            self.assertFalse(bool(auto_steps[-1].get("applied")))
