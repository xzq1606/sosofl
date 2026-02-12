import json
import tempfile
import unittest
from pathlib import Path


class TestPhaseEPipelineDataQualityRefs(unittest.TestCase):
    def test_pipeline_report_includes_data_quality_refs(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")

            def fake_screening_main():
                (out / "strategy_screening_report.json").write_text(
                    json.dumps(
                        {
                            "ts_ms": 9999999999999,
                            "universe": ["A", "B", "C"],
                            "inputs": {"days": 30, "interval": "1h"},
                            "per_symbol": {"A": [{"bars": 700}], "B": [{"bars": 700}], "C": [{"bars": 700}]},
                            "global_top": [{"symbols": 3, "sharpe_avg": 1.0, "ann_log_return": 0.1, "ann_log_return_std": 0.1}],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            def fake_data_quality_build_report(output_dir: str, cfg_path: str):
                return {"ok": True, "mode": "observe", "status": "PASS", "suggested_actions": []}

            def fake_data_quality_render_md(rep: dict) -> str:
                return "x\n"

            def fake_cost_floor_build_report(output_dir: str, cost_redline_cfg: str, execq_redline_cfg: str):
                return {"ok": True, "suggested_actions": []}

            def fake_cost_floor_render_md(rep: dict) -> str:
                return "x\n"

            old_mods = {}
            for k, v in {
                "tools.strategy_screening_report": types.SimpleNamespace(main=fake_screening_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
                "tools.data_quality_report": types.SimpleNamespace(build_report=fake_data_quality_build_report, _render_md=fake_data_quality_render_md),
                "tools.effective_cost_floor_report": types.SimpleNamespace(build_report=fake_cost_floor_build_report, _render_md=fake_cost_floor_render_md),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
                    "refresh": {"enabled": False},
                    "gates": {
                        "alpha_canary": {"enabled": True, "cfg": "x", "write_report": True},
                        "data_quality": {"enabled": True, "cfg": "cfg.json"},
                        "notional_scaler": {"enabled": False},
                        "profitability": {"enabled": False},
                        "research_guardrails": {"enabled": False},
                        "risk_budget": {"enabled": False},
                        "position_risk": {"enabled": False},
                        "concentration_budget": {"enabled": False},
                        "plan_feasibility": {"enabled": False},
                        "capacity_sensitivity": {"enabled": False},
                    },
                    "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
                refs = rep.get("refs") or {}
                self.assertTrue("data_quality_report" in refs)
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

