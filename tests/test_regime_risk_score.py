from tools.regime_risk_score import compute_regime_risk_score


def test_regime_risk_higher_in_uptrend():
    closes_up = [100 + i for i in range(80)]
    highs_up = [c * 1.01 for c in closes_up]
    lows_up = [c * 0.99 for c in closes_up]
    r_up = compute_regime_risk_score(closes_up, highs_up, lows_up, None, fast_span=8, slow_span=24)

    closes_dn = [180 - i for i in range(80)]
    highs_dn = [c * 1.01 for c in closes_dn]
    lows_dn = [c * 0.99 for c in closes_dn]
    r_dn = compute_regime_risk_score(closes_dn, highs_dn, lows_dn, None, fast_span=8, slow_span=24)

    assert r_up["ok"] is True and r_dn["ok"] is True
    assert float(r_up["risk_score"]) > float(r_dn["risk_score"])

