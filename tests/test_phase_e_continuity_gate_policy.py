import json
import os
import time
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def test_continuity_gate_not_enforced_on_testnet(tmp_path: Path, monkeypatch):
    from tools.phase_e_pipeline_controller import build_pipeline_report

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    now_ms = int(time.time() * 1000)

    _write_json(out / "healthcheck.json", {"ts_ms": now_ms, "pause_entries": False, "mode": "LIVE_TESTNET"})
    _write_json(out / "income_cursor.json", {"last_time_ms": 1000, "updated_ts_ms": now_ms})
    _write_json(out / "daily_attribution.json", {"ts_ms": now_ms, "totals": {"rows": 0, "net_income": 0.0}})
    _write_json(out / "acceptance_state.json", {"current_run_id": "run_001"})
    _write_json(out / "acceptance_runs" / "run_001" / "production_gate_report.json", {"ts_ms": now_ms, "ok": True})
    _write_jsonl(out / "executor_events.jsonl", [{"ts_ms": now_ms, "kind": "HEARTBEAT"}])

    monkeypatch.setenv("BINANCE_TESTNET", "1")
    policy = {
        "default_stage": "LIVE",
        "stages": {
            "TESTNET": {
                "precheck": {"require_health_fresh": False, "require_execution_plan_present": False},
                "refresh": {"enabled": False},
                "contracts": {"enabled": False},
                "guardrails": {"enabled": False},
                "gates": {"continuity": {"enabled": True, "enforce": False, "income_stale_cap_sec": 1, "enforce_on_codes": ["income_cursor_stale"]}},
                "upgrade": {"enabled": False},
            }
        },
        "precheck": {"require_health_fresh": False, "require_execution_plan_present": False},
        "refresh": {"enabled": False},
        "contracts": {"enabled": False},
        "guardrails": {"enabled": False},
        "gates": {"continuity": {"enabled": True, "enforce": True, "income_stale_cap_sec": 1, "enforce_on_codes": ["income_cursor_stale"]}},
        "upgrade": {"enabled": False},
        "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False, "apply_upgrade": False},
    }

    rep = build_pipeline_report(out, policy, apply=False, policy_path="")
    assert "continuity_no_go" not in [str(x) for x in rep.get("reasons", [])]


def test_continuity_gate_enforced_on_live(tmp_path: Path, monkeypatch):
    from tools.phase_e_pipeline_controller import build_pipeline_report

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    now_ms = int(time.time() * 1000)

    _write_json(out / "healthcheck.json", {"ts_ms": now_ms, "pause_entries": False, "mode": "LIVE"})
    _write_json(out / "income_cursor.json", {"last_time_ms": 1000, "updated_ts_ms": now_ms})
    _write_json(out / "daily_attribution.json", {"ts_ms": now_ms, "totals": {"rows": 0, "net_income": 0.0}})
    _write_json(out / "acceptance_state.json", {"current_run_id": "run_001"})
    _write_json(out / "acceptance_runs" / "run_001" / "production_gate_report.json", {"ts_ms": now_ms, "ok": True})
    _write_jsonl(out / "executor_events.jsonl", [{"ts_ms": now_ms, "kind": "HEARTBEAT"}])

    monkeypatch.delenv("BINANCE_TESTNET", raising=False)
    policy = {
        "default_stage": "LIVE",
        "precheck": {"require_health_fresh": False, "require_execution_plan_present": False},
        "refresh": {"enabled": False},
        "contracts": {"enabled": False},
        "guardrails": {"enabled": False},
        "gates": {"continuity": {"enabled": True, "enforce": True, "income_stale_cap_sec": 1, "enforce_on_codes": ["income_cursor_stale"]}},
        "upgrade": {"enabled": False},
        "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False, "apply_upgrade": False},
    }

    rep = build_pipeline_report(out, policy, apply=False, policy_path="")
    assert "continuity_no_go" in [str(x) for x in rep.get("reasons", [])]

