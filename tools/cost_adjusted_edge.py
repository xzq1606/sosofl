from __future__ import annotations

import math


def compute_cost_adjusted_edge(
    pump_fade_score: float,
    regime_risk_score: float,
    *,
    cost_bps_roundtrip: float,
    expected_short_funding_pay_rate: float = 0.0,
    funding_periods_in_horizon: float = 1.0,
) -> dict:
    pf = float(pump_fade_score)
    rr = float(regime_risk_score)
    cost_bps = float(cost_bps_roundtrip)

    risk_mult = max(0.0, 1.0 - (rr / 100.0))
    base_edge = pf * risk_mult

    fee_slip_penalty_score = float((cost_bps / 100.0) * 5.0)
    funding_pay_penalty_score = float((max(0.0, float(expected_short_funding_pay_rate)) * float(funding_periods_in_horizon)) * 10000.0 / 100.0 * 5.0)
    total_penalty = fee_slip_penalty_score + funding_pay_penalty_score

    edge = float(base_edge - total_penalty)
    edge = float(max(0.0, edge))

    return {
        "edge_score": edge,
        "risk_multiplier": risk_mult,
        "fee_slip_penalty_score": fee_slip_penalty_score,
        "funding_pay_penalty_score": funding_pay_penalty_score,
        "total_penalty_score": total_penalty,
    }

