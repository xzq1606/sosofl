from tools.pump_fade_score import compute_pump_fade_score


def test_pump_fade_score_positive_when_pump_then_fade():
    closes = [100, 105, 110, 120, 130, 125, 118, 112, 110]
    highs = [101, 106, 112, 122, 135, 126, 119, 113, 111]
    r = compute_pump_fade_score(
        closes,
        highs,
        pump_lookback=4,
        pump_return_threshold=0.2,
        fade_drawdown_threshold=0.1,
        recency_bars=6,
    )
    assert r["ok"] is True
    assert r["score"] > 0


def test_pump_fade_score_zero_when_no_pump():
    closes = [100, 101, 102, 103, 104, 105, 106]
    highs = [100.5, 101.5, 102.5, 103.5, 104.5, 105.5, 106.5]
    r = compute_pump_fade_score(
        closes,
        highs,
        pump_lookback=4,
        pump_return_threshold=0.2,
        fade_drawdown_threshold=0.1,
        recency_bars=6,
    )
    assert r["ok"] is False
    assert r["score"] == 0.0

