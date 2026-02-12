import json
from pathlib import Path


def test_continuity_check_warns_on_income_cursor_stale_and_daily_missing(tmp_path: Path):
    import tools.phase_e_continuity_check as cc

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)

    (out / "decision_bundle.json").write_text(json.dumps({"ts_ms": cc._now_ms()}), encoding="utf-8")
    (out / "executor_events.jsonl").write_text(json.dumps({"ts_ms": cc._now_ms()}) + "\n", encoding="utf-8")
    (out / "alerts.jsonl").write_text(json.dumps({"ts_ms": cc._now_ms()}) + "\n", encoding="utf-8")

    run_dir = out / "acceptance_runs" / "r1"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "production_gate_report.json").write_text(json.dumps({"ts_ms": cc._now_ms()}), encoding="utf-8")

    (out / "income_cursor.json").write_text(json.dumps({"last_time_ms": 1000, "updated_ts_ms": cc._now_ms()}), encoding="utf-8")
    (out / "income_events.jsonl").write_text(json.dumps({"time": 1000}) + "\n", encoding="utf-8")
    (out / "daily_attribution.json").write_text(json.dumps({"ts_ms": cc._now_ms(), "totals": {"rows": 0, "net_income": 0.0}}), encoding="utf-8")

    daily_dir = out / "daily_reports"
    daily_dir.mkdir(parents=True, exist_ok=True)
    (daily_dir / "daily_summary_20260212.json").write_text(json.dumps({"date": "20260212"}), encoding="utf-8")

    contracts_cfg = tmp_path / "contracts.json"
    contracts_cfg.write_text(json.dumps({"contracts": []}), encoding="utf-8")

    rep = cc.build_continuity_report(out, window_minutes=60, contracts_cfg=str(contracts_cfg), max_gate_age_sec=3600, max_events_age_sec=900)

    codes = {i.get("code") for i in rep.get("issues", []) if isinstance(i, dict)}
    assert "income_cursor_stale" in codes
    assert "daily_attribution_empty" in codes
    assert "daily_summary_missing_days" in codes
    acts = {a.get("action") for a in rep.get("suggested_actions", []) if isinstance(a, dict)}
    assert "RUN_DAILY_REPORTS_BACKFILL_REPORT" in acts
    assert "RUN_DAILY_REPORTS_BACKFILL_STUB" in acts


def test_continuity_check_warns_on_daily_stub_days(tmp_path: Path):
    import tools.phase_e_continuity_check as cc

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    now_ms = cc._now_ms()

    (out / "decision_bundle.json").write_text(json.dumps({"ts_ms": now_ms}), encoding="utf-8")
    (out / "executor_events.jsonl").write_text(json.dumps({"ts_ms": now_ms}) + "\n", encoding="utf-8")
    (out / "alerts.jsonl").write_text(json.dumps({"ts_ms": now_ms}) + "\n", encoding="utf-8")

    run_dir = out / "acceptance_runs" / "r1"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "production_gate_report.json").write_text(json.dumps({"ts_ms": now_ms}), encoding="utf-8")

    daily_dir = out / "daily_reports"
    daily_dir.mkdir(parents=True, exist_ok=True)
    (daily_dir / "daily_summary_20260212.json").write_text(json.dumps({"date": "20260212", "backfill": {"kind": "stub"}}), encoding="utf-8")

    contracts_cfg = tmp_path / "contracts.json"
    contracts_cfg.write_text(json.dumps({"contracts": []}), encoding="utf-8")

    rep = cc.build_continuity_report(out, window_minutes=60, contracts_cfg=str(contracts_cfg), max_gate_age_sec=3600, max_events_age_sec=900)
    codes = {i.get("code") for i in rep.get("issues", []) if isinstance(i, dict)}
    assert "daily_summary_stub_days" in codes
    acts = {a.get("action") for a in rep.get("suggested_actions", []) if isinstance(a, dict)}
    assert "RUN_DAILY_REPORTS_BACKFILL_REPORT" in acts
    assert "RUN_DAILY_REPORTS_BACKFILL_RECONSTRUCT" in acts
