from tools.pump_fade_signal_report import detect_pump_fade_events


def test_detect_pump_fade_events_simple_case():
    closes = [100, 110, 120, 130, 125, 118, 115, 112, 111, 110]
    highs = [101, 112, 122, 135, 126, 119, 116, 113, 112, 111]
    lows = [99, 109, 119, 129, 120, 117, 114, 111, 110, 109]

    ev = detect_pump_fade_events(
        closes,
        highs,
        lows,
        pump_lookback=3,
        pump_return_threshold=0.25,
        fade_lookahead=3,
        fade_drawdown_threshold=0.10,
        min_spacing=1,
    )
    assert len(ev) >= 1
    assert ev[0]["pump_return"] >= 0.25
    assert ev[0]["fade_drawdown"] >= 0.10

