import json
import time
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def test_backfill_reconstruct_writes_reconstructed_summary(tmp_path: Path):
    from tools.daily_reports_backfill import main as backfill_main

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    (out / "daily_reports").mkdir(parents=True, exist_ok=True)
    (out / "daily_beta_scans").mkdir(parents=True, exist_ok=True)
    now_ms = int(time.time() * 1000)

    date = "20260114"
    (out / "daily_beta_scans" / f"beta_scan_{date}.csv").write_text("x\n", encoding="utf-8")
    (out / "daily_beta_scans" / f"symbols_whitelist_{date}.csv").write_text("x\n", encoding="utf-8")
    _write_json(out / "daily_reports" / f"m5_exec_quality_report_{date}.json", {"ok": True, "ts_ms": now_ms})
    _write_json(out / f"exec_quality_daily_{date}.json", {"ok": True, "ts_ms": now_ms})
    _write_json(out / "daily_reports" / f"execute_plan_result_{date}.json", {"ok": True, "ts_ms": now_ms})
    run_dir = out / "acceptance_runs" / "run_001"
    _write_json(run_dir / "production_gate_report.json", {"ok": True, "ts_ms": 1768348800000})

    rc = int(
        backfill_main(
            [
                "--run-dir",
                str(out),
                "--start-date",
                date,
                "--end-date",
                date,
                "--mode",
                "reconstruct",
                "--overwrite",
            ]
        )
    )
    assert rc == 0
    p = out / "daily_reports" / f"daily_summary_{date}.json"
    obj = json.loads(p.read_text(encoding="utf-8"))
    assert obj.get("backfill", {}).get("kind") == "reconstructed"
    assert obj.get("gate_ok") is True

