import json
import time
from pathlib import Path


def _write_jsonl(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


def _write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def test_m6_soak_check_respects_end_window(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OUTPUT_DIR", raising=False)
    monkeypatch.delenv("OUTPUT_DIR_STRICT", raising=False)

    cfg = {
        "version": 1,
        "window_hours": 6,
        "min_hours_covered": 3,
        "max_snapshot_gap_sec": 180,
        "require_recon_severity": ["OK"],
        "max_only_reduce_events": 5,
        "disallow_halt": True,
    }
    _write_json(tmp_path / "cfg.json", cfg)

    now_ms = int(time.time() * 1000)
    t0 = now_ms - int(3.2 * 3600 * 1000)
    step = 15_000
    n = 722
    snaps = [{"ts_ms": t0 + i * step} for i in range(n)]
    gap_after_end = [
        {"ts_ms": snaps[-1]["ts_ms"] + 400_000},
        {"ts_ms": snaps[-1]["ts_ms"] + 415_000},
    ]
    _write_jsonl(tmp_path / "reports" / "live_pnl_snapshot.jsonl", snaps + gap_after_end)
    _write_jsonl(tmp_path / "reports" / "reconciliation_report.jsonl", [{"ts_ms": snaps[-1]["ts_ms"], "severity": "OK"}])
    _write_jsonl(tmp_path / "reports" / "risk_events.jsonl", [{"ts_ms": snaps[-1]["ts_ms"], "new_mode": "NORMAL"}])

    _write_json(tmp_path / "reports" / "m6_soak_start.json", {"ts_ms": t0})
    _write_json(tmp_path / "reports" / "m6_soak_end.json", {"ts_ms": snaps[-1]["ts_ms"]})

    from tools import m6_soak_check

    m6_soak_check.main(str(tmp_path / "cfg.json"))


def test_m6_soak_check_fails_without_end_when_gap_present(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OUTPUT_DIR", raising=False)
    monkeypatch.delenv("OUTPUT_DIR_STRICT", raising=False)

    cfg = {
        "version": 1,
        "window_hours": 6,
        "min_hours_covered": 3,
        "max_snapshot_gap_sec": 180,
        "require_recon_severity": ["OK"],
        "max_only_reduce_events": 5,
        "disallow_halt": True,
    }
    _write_json(tmp_path / "cfg.json", cfg)

    now_ms = int(time.time() * 1000)
    t0 = now_ms - int(3.2 * 3600 * 1000)
    step = 15_000
    n = 722
    snaps = [{"ts_ms": t0 + i * step} for i in range(n)]
    snaps_gap = snaps + [{"ts_ms": snaps[-1]["ts_ms"] + 400_000}]

    _write_jsonl(tmp_path / "reports" / "live_pnl_snapshot.jsonl", snaps_gap)
    _write_jsonl(tmp_path / "reports" / "reconciliation_report.jsonl", [{"ts_ms": snaps[-1]["ts_ms"], "severity": "OK"}])
    _write_jsonl(tmp_path / "reports" / "risk_events.jsonl", [{"ts_ms": snaps[-1]["ts_ms"], "new_mode": "NORMAL"}])

    _write_json(tmp_path / "reports" / "m6_soak_start.json", {"ts_ms": t0})

    from tools import m6_soak_check

    try:
        m6_soak_check.main(str(tmp_path / "cfg.json"))
    except SystemExit as e:
        assert "max_gap_ms" in str(e)
    else:
        raise AssertionError("Expected SystemExit due to max_gap_ms")
