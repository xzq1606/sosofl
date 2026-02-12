import json
from pathlib import Path


def test_m17_counts_non_ops_only_reduce(tmp_path: Path):
    import tools.m17_a_to_b_gate as m

    p = tmp_path / "risk_events.jsonl"
    rows = [
        {"ts_ms": 1000, "new_mode": "ONLY_REDUCE", "reason": "ops_pause:official_alignment"},
        {"ts_ms": 2000, "new_mode": "ONLY_REDUCE", "reason": "connectivity_failed"},
        {"ts_ms": 3000, "new_mode": "HALT", "reason": "TIME_SKEW"},
    ]
    p.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")
    stat = m._count_risk_modes(p, start_ms=0, end_ms=10_000, ignore_only_reduce_reason_prefixes=["ops_pause"], ignore_only_reduce_reason_substrings=["FORCED"])
    assert int(stat["only_reduce_transitions_raw"]) == 2
    assert int(stat["only_reduce_transitions"]) == 1
    assert int(stat["only_reduce_transitions_ignored"]) == 1
    assert int(stat["halt_transitions"]) == 1

