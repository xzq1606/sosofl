def test_local_tops_window_size_affects_candidates():
    from tools.top_digit_preference_analyzer import _local_tops

    ts = list(range(10))
    highs = [1, 2, 3, 2, 4, 2, 5, 2, 1, 0]
    k1 = _local_tops(ts, highs, k=1)
    k2 = _local_tops(ts, highs, k=2)
    assert 2 in k1 and 6 in k1
    assert 2 not in k2
    assert 6 in k2
