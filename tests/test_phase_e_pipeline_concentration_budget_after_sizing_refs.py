import json
import tempfile
import unittest
from pathlib import Path


class TestPhaseEPipelineConcentrationBudgetAfterSizingRefs(unittest.TestCase):
    def test_pipeline_includes_after_sizing_budget_refs(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            def fake_conc_build_report(output_dir: str, cfg_path: str, plan_path_override=None):
                if plan_path_override:
                    return {"ok": True, "mode": "observe", "status": "PASS", "suggested_actions": []}
                return {"ok": True, "mode": "observe", "status": "FAIL", "suggested_actions": [{"action": "HOLD_UPGRADE", "reason": "concentration_budget_fail"}]}

            def fake_conc_render_md(rep: dict) -> str:
                return "x\n"

            def fake_sizing_build_report(output_dir: str, cfg_path: str, apply: bool):
                return {"ok": True, "mode": "observe", "status": "PASS", "outputs": {"sized_plan_latest": "sized.csv"}, "suggested_actions": []}

            def fake_sizing_render_md(rep: dict) -> str:
                return "x\n"

            def fake_cost_floor_build_report(output_dir: str, cost_redline_cfg: str, execq_redline_cfg: str):
                return {"ok": True, "suggested_actions": []}

            def fake_cost_floor_render_md(rep: dict) -> str:
                return "x\n"

            def fake_risk_budget_build_report(output_dir: str, cfg_path: str):
                return {"ok": True, "mode": "observe", "status": "PASS", "suggested_actions": []}

            def fake_risk_budget_render_md(rep: dict) -> str:
                return "x\n"

            def fake_position_risk_build_report(output_dir: str, cfg_path: str):
                return {"ok": True, "mode": "observe", "status": "PASS", "suggested_actions": []}

            def fake_position_risk_render_md(rep: dict) -> str:
                return "x\n"

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
                "tools.concentration_budget_report": types.SimpleNamespace(build_report=fake_conc_build_report, _render_md=fake_conc_render_md),
                "tools.concentration_plan_sizer": types.SimpleNamespace(build_report=fake_sizing_build_report, _render_md=fake_sizing_render_md),
                "tools.effective_cost_floor_report": types.SimpleNamespace(build_report=fake_cost_floor_build_report, _render_md=fake_cost_floor_render_md),
                "tools.risk_budget_report": types.SimpleNamespace(build_report=fake_risk_budget_build_report, _render_md=fake_risk_budget_render_md),
                "tools.position_risk_report": types.SimpleNamespace(build_report=fake_position_risk_build_report, _render_md=fake_position_risk_render_md),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {
                        "alpha_canary": {"enabled": True, "cfg": "x", "write_report": True},
                        "profitability": {"enabled": False},
                        "concentration_budget": {"enabled": True, "cfg": "cfg.json"},
                        "concentration_sizing": {"enabled": True, "cfg": "cfg.json"},
                        "risk_budget": {"enabled": True, "cfg": "cfg.json"},
                        "position_risk": {"enabled": True, "cfg": "cfg.json"},
                    },
                    "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
                refs = rep.get("refs") or {}
                self.assertTrue("concentration_budget_after_sizing_report" in refs)
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

