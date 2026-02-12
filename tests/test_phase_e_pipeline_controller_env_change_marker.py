import json
import sys
import tempfile
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))


def test_phase_e_pipeline_controller_blocks_resume_when_env_changed_after_last_exec():
    import tools.phase_e_pipeline_controller as ctl

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
        (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999, "pause_entries": False}, ensure_ascii=False), encoding="utf-8")
        (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
        (out / "execute_plan_result.json").write_text(json.dumps({"ts_ms": 9999999999000, "dry_run": False}, ensure_ascii=False), encoding="utf-8")
        (out / "phase_e_env_change_marker.json").write_text(json.dumps({"ts_ms": 9999999999500, "kind": "apply"}, ensure_ascii=False), encoding="utf-8")

        policy = {
            "precheck": {"require_health_fresh": False, "require_execution_plan_present": True, "require_execute_plan_confirmed": False},
            "refresh": {"enabled": False},
            "hard_gates": {"reconciliation": {"enabled": False}, "only_reduce": {"enabled": False}},
            "gates": {"alpha_canary": {"enabled": False}, "profitability": {"enabled": False}, "exec_quality_redline": {"enabled": False}, "cost_deviation_redline": {"enabled": False}, "notional_scaler": {"enabled": False}},
            "contracts": {"enabled": False},
            "guardrails": {"enabled": False},
            "upgrade": {"enabled": False},
            "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
        }
        rep = ctl.build_pipeline_report(out, policy, apply=False)
        acts = rep.get("suggested_actions", [])
        assert any(isinstance(a, dict) and a.get("action") == "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO" and a.get("reason") == "execute_plan:ENV_CHANGED" for a in acts)
