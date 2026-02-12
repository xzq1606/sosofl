import json
import tempfile
from pathlib import Path


def test_m16_upgrade_gate_pump_fade_check_passes_when_ok_and_fresh():
    import tools.m16_phase_e_upgrade_gate as m16

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        start_ms, end_ms = m16._utc_day_window_ms("20260102")
        (out / "pump_fade_gate_report.json").write_text(
            json.dumps({"ts_ms": start_ms + 1000, "ok": True, "decision_weight_mult": 1.0}, ensure_ascii=False),
            encoding="utf-8",
        )
        ok, detail, reasons = m16._check_pump_fade_gate(out, {"pump_fade_gate": {"enabled": True}}, (start_ms, end_ms))
        assert ok is True
        assert detail.get("present") is True
        assert reasons == []


def test_m16_upgrade_gate_pump_fade_check_fails_when_missing():
    import tools.m16_phase_e_upgrade_gate as m16

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        start_ms, end_ms = m16._utc_day_window_ms("20260102")
        ok, _, reasons = m16._check_pump_fade_gate(out, {"pump_fade_gate": {"enabled": True}}, (start_ms, end_ms))
        assert ok is False
        assert "missing_pump_fade_gate_report" in reasons

