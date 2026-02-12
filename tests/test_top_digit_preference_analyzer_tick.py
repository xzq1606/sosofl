def test_estimate_tick_from_values():
    from tools.top_digit_preference_analyzer import _estimate_tick

    xs = [96.78, 96.79, 96.80, 96.81]
    tick = _estimate_tick(xs, scale=100000000)
    assert tick is not None
    assert abs(tick - 0.01) < 1e-9

