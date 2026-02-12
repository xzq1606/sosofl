import contextlib
import io
import json
import tempfile
import time
from pathlib import Path


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def test_handover_check_includes_oneclick_when_enabled():
    from tools.handover_check import main as handover_main

    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        now_ms = int(time.time() * 1000)

        (out / "healthcheck.json").write_text(json.dumps({"ts_ms": now_ms, "pause_entries": False}), encoding="utf-8")
        _write_jsonl(out / "live_pnl_snapshot.jsonl", [{"ts_ms": now_ms, "today_income": {"fees": 0.1}, "account": {"positions_count": 0}}])
        _write_jsonl(out / "reconciliation_report.jsonl", [{"ts_ms": now_ms, "ok": True, "counts": {"open_orders": 0, "positions": 0}, "diffs": []}])
        _write_jsonl(out / "executor_events.jsonl", [{"ts_ms": now_ms, "kind": "HEALTHCHECK"}])
        _write_jsonl(out / "alerts.jsonl", [{"ts_ms": now_ms, "level": "INFO", "msg": "ok"}])

        (out / "daily_status.json").write_text(
            json.dumps({"ts_ms": now_ms, "attribution": {"ok": True}, "cost_deviation_report": {"ok": True}}, ensure_ascii=False),
            encoding="utf-8",
        )
        (out / "daily_status_simple.md").write_text("x\n", encoding="utf-8")
        _write_jsonl(out / "income_events.jsonl", [{"time": now_ms}])
        (out / "income_cursor.json").write_text(json.dumps({"last_time_ms": now_ms, "updated_ts_ms": now_ms}), encoding="utf-8")
        (out / "daily_attribution.json").write_text(json.dumps({"ts_ms": now_ms, "totals": {"rows": 1, "net_income": 0.0}}), encoding="utf-8")
        (out / "cost_assumptions.json").write_text(json.dumps({"ts_ms": now_ms}), encoding="utf-8")
        (out / "cost_deviation_report.json").write_text(json.dumps({"ts_ms": now_ms}), encoding="utf-8")
        (out / "build_info.json").write_text(json.dumps({"ts_ms": now_ms, "content_hash": "x"}), encoding="utf-8")

        (out / "decision_bundle.json").write_text(json.dumps({"ts_ms": now_ms, "decision": "GO"}, ensure_ascii=False), encoding="utf-8")
        (out / "acceptance_state.json").write_text(json.dumps({"current_run_id": "run_001"}, ensure_ascii=False), encoding="utf-8")
        run_dir = out / "acceptance_runs" / "run_001"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "production_gate_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True}, ensure_ascii=False), encoding="utf-8")
        (out / "daily_reports").mkdir(parents=True, exist_ok=True)
        (out / "daily_reports" / "phase_e_auto_conclude_latest.json").write_text(
            json.dumps({"ts_ms": now_ms, "status": "READY_TO_UPGRADE", "evidence": {"production_gate": {"latest": {"report_path": str((run_dir / "production_gate_report.json").resolve()).replace("\\", "/")}}}}, ensure_ascii=False),
            encoding="utf-8",
        )
        plan = out / "execution_plan_20260101.csv"
        plan.write_text("Symbol,TargetNotional\nBTCUSDT,100\nETHUSDT,100\n", encoding="utf-8")
        (out / "execute_plan_result.json").write_text(
            json.dumps({"ts_ms": now_ms, "run_id": "run_001", "plan_hash": "h", "plan_path": str(plan).replace("\\", "/"), "dry_run": False, "results": []}, ensure_ascii=False),
            encoding="utf-8",
        )

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            rc = int(handover_main(["--output-dir", str(out), "--pretty"]))
        assert rc == 0
        rep = json.loads(buf.getvalue())
        oc = rep.get("checks", {}).get("oneclick_bundle", {})
        assert isinstance(oc, dict)
        assert oc.get("ok") is True
        assert isinstance(oc.get("next"), dict)
        assert "line" in oc.get("next")
        triage = rep.get("checks", {}).get("triage", {})
        assert isinstance(triage, dict)
        next_actions = rep.get("checks", {}).get("next_actions", [])
        assert isinstance(next_actions, list)

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2), contextlib.redirect_stderr(io.StringIO()):
            rc2 = int(handover_main(["--output-dir", str(out), "--write-default", "--pretty"]))
        assert rc2 == 0
        rep2 = json.loads(buf2.getvalue())
        assert isinstance(rep2.get("report_path", ""), str)
        assert rep2.get("report_path", "").strip()
