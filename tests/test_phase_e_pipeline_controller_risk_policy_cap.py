def test_risk_policy_max_positions_count_reads_relative_path():
    import tools.phase_e_pipeline_controller as p

    v = p._risk_policy_max_positions_count("configs/risk_policies/risk_policy_rollout_2k.json")
    assert v == 4

