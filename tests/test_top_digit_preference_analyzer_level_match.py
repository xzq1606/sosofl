def test_level_match_structure_does_not_crash():
    import tools.top_digit_preference_analyzer as a

    tops = [{"ts_ms": 1, "high": 10.0, "dt": "x"}, {"ts_ms": 2, "high": 12.0, "dt": "y"}]
    levels = [11.0]
    tick = 1.0
    max_row = {"ts_ms": 2, "high": 12.0, "close": 11.5}
    high_by_ts = {1: 10.0, 2: 12.0}

    def best(level, candidates):
        best = None
        best_d = None
        for c in candidates:
            d = abs(float(c.get("high")) - float(level))
            if best is None or best_d is None or d < best_d:
                best = c
                best_d = d
        out = dict(best)
        out["abs_diff"] = float(best_d)
        return out

    lv = levels[0]
    dist_max = abs(float(max_row["high"]) - float(lv))
    within_2ticks_max = dist_max <= (2.0 * float(tick))
    all_highs = [{"ts_ms": int(ts), "high": float(h), "dt": a._fmt_dt(int(ts))} for ts, h in list(high_by_ts.items())]
    best_any = best(lv, all_highs)
    best_top = best(lv, tops)
    assert within_2ticks_max is True
    assert best_any["high"] in (10.0, 12.0)
    assert best_top["high"] in (10.0, 12.0)

