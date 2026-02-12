from tools.cost_adjusted_edge import compute_cost_adjusted_edge


def test_cost_adjusted_edge_penalizes_risk_and_cost():
    a = compute_cost_adjusted_edge(80, 20, cost_bps_roundtrip=8)
    b = compute_cost_adjusted_edge(80, 80, cost_bps_roundtrip=8)
    c = compute_cost_adjusted_edge(80, 20, cost_bps_roundtrip=20)
    assert a["edge_score"] > b["edge_score"]
    assert a["edge_score"] > c["edge_score"]

