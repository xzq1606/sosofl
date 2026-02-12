import os


def test_official_alignment_changed_does_not_pause_by_default():
    import tools.binance_official_alignment_monitor as m

    env0 = dict(os.environ)
    try:
        os.environ.pop("OFFICIAL_ALIGN_PAUSE_ON_CHANGE", None)
        os.environ.pop("OFFICIAL_ALIGN_DISABLE_CANARY_PAUSE", None)
        os.environ["OFFICIAL_ALIGN_CANARY_FAILS_FOR_ONLY_REDUCE"] = "2"
        os.environ["OFFICIAL_ALIGN_CHANGE_RUNS_FOR_ONLY_REDUCE"] = "1"
        st, dec = m._decide_only_reduce(state={}, changed=["derivatives_change_log"], canary_ok=None, enforce_only_reduce=True)
        assert dec["should_pause_entries"] is False
        assert st["consecutive_changed_runs"] == 1
    finally:
        os.environ.clear()
        os.environ.update(env0)


def test_official_alignment_canary_consecutive_failures_pause():
    import tools.binance_official_alignment_monitor as m

    env0 = dict(os.environ)
    try:
        os.environ.pop("OFFICIAL_ALIGN_PAUSE_ON_CHANGE", None)
        os.environ.pop("OFFICIAL_ALIGN_DISABLE_CANARY_PAUSE", None)
        os.environ["OFFICIAL_ALIGN_CANARY_FAILS_FOR_ONLY_REDUCE"] = "2"
        st1, dec1 = m._decide_only_reduce(state={}, changed=[], canary_ok=False, enforce_only_reduce=True)
        assert dec1["should_pause_entries"] is False
        st2, dec2 = m._decide_only_reduce(state=st1, changed=[], canary_ok=False, enforce_only_reduce=True)
        assert dec2["should_pause_entries"] is True
        assert any("signed_canary_failed_consecutive=2 cap=2" in r for r in dec2["reasons"])
    finally:
        os.environ.clear()
        os.environ.update(env0)


def test_official_alignment_pause_on_change_when_enabled():
    import tools.binance_official_alignment_monitor as m

    env0 = dict(os.environ)
    try:
        os.environ["OFFICIAL_ALIGN_PAUSE_ON_CHANGE"] = "1"
        os.environ["OFFICIAL_ALIGN_CHANGE_RUNS_FOR_ONLY_REDUCE"] = "2"
        st1, dec1 = m._decide_only_reduce(state={}, changed=["usdm_general_info"], canary_ok=None, enforce_only_reduce=True)
        assert dec1["should_pause_entries"] is False
        st2, dec2 = m._decide_only_reduce(state=st1, changed=["usdm_general_info"], canary_ok=None, enforce_only_reduce=True)
        assert dec2["should_pause_entries"] is True
        assert any("official_changed_consecutive=2 cap=2" in r for r in dec2["reasons"])
    finally:
        os.environ.clear()
        os.environ.update(env0)

