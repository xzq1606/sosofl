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


def test_handover_check_write_default_writes_report_path():
    from tools.handover_check import main as handover_main

    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        now_ms = int(time.time() * 1000)

        (out / "healthcheck.json").write_text(json.dumps({"ts_ms": now_ms, "mode": "DRY_RUN", "pause_entries": False}), encoding="utf-8")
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

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            rc = int(handover_main(["--output-dir", str(out), "--pretty", "--no-oneclick", "--write-default"]))
        assert rc == 0
        rep = json.loads(buf.getvalue())
        p = str(rep.get("report_path", "") or "")
        assert p
        assert Path(p).exists()
        rep2 = json.loads(Path(p).read_text(encoding="utf-8"))
        assert rep2.get("output_dir") == str(out).replace("\\", "/")

