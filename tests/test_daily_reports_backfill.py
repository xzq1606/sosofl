import json
from pathlib import Path


def test_daily_reports_backfill_writes_stub_files(tmp_path: Path):
    from tools.daily_reports_backfill import main as backfill_main

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)

    rc = int(
        backfill_main(
            [
                "--run-dir",
                str(out),
                "--start-date",
                "20260114",
                "--end-date",
                "20260115",
                "--mode",
                "stub",
            ]
        )
    )
    assert rc == 0
    p1 = out / "daily_reports" / "daily_summary_20260114.json"
    p2 = out / "daily_reports" / "b_stage_summary_20260114.json"
    assert p1.exists()
    assert p2.exists()
    obj = json.loads(p1.read_text(encoding="utf-8"))
    assert obj.get("backfill", {}).get("kind") == "stub"


def test_daily_reports_backfill_report_mode(tmp_path: Path, capsys):
    from tools.daily_reports_backfill import main as backfill_main

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    rc = int(backfill_main(["--run-dir", str(out), "--start-date", "20260114", "--end-date", "20260114", "--mode", "report"]))
    assert rc == 0
    stdout = capsys.readouterr().out
    obj = json.loads(stdout)
    assert obj.get("ok") is True
    assert obj.get("mode") == "report"
