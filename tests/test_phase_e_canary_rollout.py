import json
import sys
import tempfile
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))


def test_phase_e_canary_rollout_dry_run_writes_report():
    import tools.phase_e_canary_rollout as mod

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "decision_bundle.json").write_text(
            json.dumps({"decision": "GO", "action": "CONTINUE", "freeze_change": False}, ensure_ascii=False),
            encoding="utf-8",
        )
        env_path = out / "env.phase_e"
        env_path.write_text("MAX_TOTAL_NOTIONAL=300\nRISK_POLICY_PATH=configs/risk_policies/risk_policy_rollout_300.json\n", encoding="utf-8")
        override_path = out / "override.conf"
        override_path.write_text("[Service]\nEnvironment=PHASEE_PRODUCTION_GATE_PROFILE=rollout_300_canary\n", encoding="utf-8")

        rc = mod.main(
            [
                "--output-dir",
                str(out),
                "--mode",
                "notional",
                "--max-total-notional",
                "320",
                "--env-path",
                str(env_path),
                "--gate-override-path",
                str(override_path),
                "--dry-run",
            ]
        )
        assert rc == 0
        runs = sorted((out / "canary_rollouts").glob("run_*/canary_rollout_report.json"))
        assert runs
        rep = json.loads(runs[-1].read_text(encoding="utf-8"))
        assert rep.get("mode") == "notional"
        assert rep.get("dry_run") is True
        assert rep.get("would_change") is True
        assert "MAX_TOTAL_NOTIONAL" in (rep.get("changed_keys") or [])


def test_phase_e_canary_rollout_notional_scaler_mode_reads_report():
    import tools.phase_e_canary_rollout as mod

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "decision_bundle.json").write_text(
            json.dumps({"decision": "GO", "action": "CONTINUE", "freeze_change": False}, ensure_ascii=False),
            encoding="utf-8",
        )
        (out / "notional_scaler_report.json").write_text(
            json.dumps({"recommended_max_total_notional": 123.4}, ensure_ascii=False),
            encoding="utf-8",
        )
        env_path = out / "env.phase_e"
        env_path.write_text("MAX_TOTAL_NOTIONAL=300\n", encoding="utf-8")
        override_path = out / "override.conf"
        override_path.write_text("[Service]\nEnvironment=PHASEE_PRODUCTION_GATE_PROFILE=rollout_300_canary\n", encoding="utf-8")

        rc = mod.main(
            [
                "--output-dir",
                str(out),
                "--mode",
                "notional_scaler",
                "--env-path",
                str(env_path),
                "--gate-override-path",
                str(override_path),
                "--dry-run",
            ]
        )
        assert rc == 0
        runs = sorted((out / "canary_rollouts").glob("run_*/canary_rollout_report.json"))
        rep = json.loads(runs[-1].read_text(encoding="utf-8"))
        assert rep.get("desired", {}).get("MAX_TOTAL_NOTIONAL") == "123"
