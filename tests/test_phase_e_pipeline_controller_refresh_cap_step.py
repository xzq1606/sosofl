import json
from pathlib import Path


def test_pipeline_refresh_max_positions_capped_by_risk_policy(tmp_path: Path, monkeypatch):
    import tools.phase_e_pipeline_controller as pc

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    (out / "healthcheck.json").write_text(json.dumps({"ts_ms": pc._now_ms()}), encoding="utf-8")
    (out / "execution_plan_latest.txt").write_text("x", encoding="utf-8")

    monkeypatch.setenv("RISK_POLICY_PATH", "configs/risk_policies/risk_policy_rollout_2k.json")

    def _noop(module_name: str, argv: list[str]) -> int:
        return 0

    monkeypatch.setattr(pc, "_run_module_main", _noop)

    policy = pc._read_json(Path("configs/phase_e_pipeline_policy.json"))
    policy["refresh"] = dict(policy.get("refresh", {}))
    policy["refresh"]["enabled"] = True
    policy["refresh"]["publish"] = False
    policy["refresh"]["max_positions"] = 99
    rep = pc.build_pipeline_report(out, policy, apply=False)
    step = [s for s in rep["steps"] if s.get("step") == "strategy_refresh"][0]
    assert step["risk_policy_max_positions_count"] == 4
    assert step["max_positions_effective"] == 4

