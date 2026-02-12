import json
import tempfile
from pathlib import Path


def test_m16_risk_events_ignores_ops_pause_only_reduce():
    from tools.m16_phase_e_upgrade_gate import _check_risk_events

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        p = out / "risk_events.jsonl"
        rows = [
            {"ts_ms": 1000, "new_mode": "ONLY_REDUCE", "reason": "ops_pause"},
            {"ts_ms": 2000, "new_mode": "ONLY_REDUCE", "reason": "ops_pause:official_alignment"},
            {"ts_ms": 3000, "new_mode": "ONLY_REDUCE", "reason": "connectivity_failed:FORCED"},
            {"ts_ms": 4000, "new_mode": "ONLY_REDUCE", "reason": "api_fetch_failed:PROBE_RC"},
            {"ts_ms": 5000, "new_mode": "HALT", "reason": "something"},
        ]
        p.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")

        cfg = {"risk_events": {"only_reduce_transitions_cap": 0, "halt_transitions_cap": 1}}
        ok, detail, reasons = _check_risk_events(out, cfg, window=(0, 10_000))
        assert ok is False
        assert detail["metrics"]["only_reduce_transitions"] == 1
        assert detail["metrics"]["only_reduce_transitions_raw"] == 4
        assert detail["metrics"]["halt_transitions"] == 1
        assert any("only_reduce_transitions=1 cap=0" in r for r in reasons)

