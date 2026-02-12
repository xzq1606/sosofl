import json
import time
from pathlib import Path


def test_soak_summary_reads_last_line_without_newline(tmp_path: Path):
    out_dir = tmp_path
    now_ms = int(time.time() * 1000)
    (out_dir / "live_pnl_snapshot.jsonl").write_text(
        json.dumps({"ts_ms": now_ms - 60000, "kind": "LIVE_PNL_SNAPSHOT"}) + "\n" + json.dumps({"ts_ms": now_ms, "kind": "LIVE_PNL_SNAPSHOT"}),
        encoding="utf-8",
    )
    (out_dir / "reconciliation_report.jsonl").write_text(json.dumps({"ts_ms": now_ms, "severity": "OK"}), encoding="utf-8")
    (out_dir / "risk_events.jsonl").write_text("", encoding="utf-8")

    from tools.soak_summary import generate_soak_summary

    cfg = {
        "window_hours": 0.25,
        "require_recon_severity": ["OK"],
        "max_only_reduce_events": 1,
        "disallow_halt": True,
    }
    out = generate_soak_summary(out_dir, cfg, "inline")
    assert out["recon"]["last_severity"] == "OK"


def test_soak_summary_ignores_forced_only_reduce_by_default(tmp_path: Path):
    out_dir = tmp_path
    now_ms = int(time.time() * 1000)
    (out_dir / "reconciliation_report.jsonl").write_text(json.dumps({"ts_ms": now_ms, "severity": "OK"}) + "\n", encoding="utf-8")
    (out_dir / "risk_events.jsonl").write_text(
        json.dumps({"ts_ms": now_ms - 10_000, "new_mode": "ONLY_REDUCE", "reason": "connectivity_failed:FORCED"}) + "\n",
        encoding="utf-8",
    )

    from tools.soak_summary import generate_soak_summary

    cfg = {
        "window_hours": 1.0,
        "require_recon_severity": ["OK"],
        "max_only_reduce_events": 0,
        "disallow_halt": True,
    }
    out = generate_soak_summary(out_dir, cfg, "inline")
    assert out["status"] == "PASS"
    assert out["risk"]["only_reduce_events_raw"] == 1
    assert out["risk"]["only_reduce_events_ignored"] == 1
    assert out["risk"]["only_reduce_events"] == 0


def test_soak_summary_counts_manual_only_reduce(tmp_path: Path):
    out_dir = tmp_path
    now_ms = int(time.time() * 1000)
    (out_dir / "reconciliation_report.jsonl").write_text(json.dumps({"ts_ms": now_ms, "severity": "OK"}) + "\n", encoding="utf-8")
    (out_dir / "risk_events.jsonl").write_text(
        json.dumps({"ts_ms": now_ms - 10_000, "new_mode": "ONLY_REDUCE", "reason": "ops_pause"}) + "\n",
        encoding="utf-8",
    )

    from tools.soak_summary import generate_soak_summary

    cfg = {
        "window_hours": 1.0,
        "require_recon_severity": ["OK"],
        "max_only_reduce_events": 0,
        "disallow_halt": True,
    }
    out = generate_soak_summary(out_dir, cfg, "inline")
    assert out["status"] == "FAIL"
    assert "only_reduce_events=" in " ".join(out.get("reasons", []))
