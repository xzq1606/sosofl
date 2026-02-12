import os


def test_auto_upgrade_min_sum_net_income_profile_override(monkeypatch):
    import tools.phase_e_auto_upgrade as u

    monkeypatch.setenv("PHASEE_AUTO_UPGRADE_MIN_SUM_NET_INCOME", "1.0")
    monkeypatch.setenv("PHASEE_AUTO_UPGRADE_MIN_SUM_NET_INCOME_ROLLOUT_2K", "5.0")
    assert u._get_min_sum_net_income("rollout_100") == 1.0
    assert u._get_min_sum_net_income("rollout_2k") == 5.0

