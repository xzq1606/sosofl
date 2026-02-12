import json
import time
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def test_m16_treats_stub_as_missing(tmp_path: Path):
    from tools.m16_phase_e_upgrade_gate import _check_stability

    daily = tmp_path / "daily_reports"
    daily.mkdir(parents=True, exist_ok=True)
    latest = "20260212"
    _write_json(daily / f"daily_summary_{latest}.json", {"date": latest, "gate_ok": True})
    _write_json(daily / "daily_summary_20260211.json", {"date": "20260211", "backfill": {"kind": "stub"}, "gate_ok": True})

    ok, detail, reasons = _check_stability(daily, latest, {"stability": {"required_consecutive_days": 2, "field": "gate_ok", "require_calendar_consecutive": True}})
    assert ok is False
    assert any(str(r).startswith("missing_daily_summary=") for r in reasons)

