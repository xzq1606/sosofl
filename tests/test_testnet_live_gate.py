import json
import time
from pathlib import Path

import pytest


def _write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def test_testnet_live_gate_pass(tmp_path: Path):
    from tools.testnet_live_gate import main

    out = tmp_path / "out"
    now_ms = int(time.time() * 1000)
    _write_json(
        out / "healthcheck.json",
        {
            "ts_ms": now_ms,
            "mode": "LIVE",
            "pause_entries": False,
            "connectivity": {"ok": True, "failed_categories": []},
            "api": {"probe": {"ok": True}},
        },
    )

    for i in range(12):
        _append_jsonl(out / "executor_events.jsonl", {"ts_ms": now_ms + i * 1000, "kind": "EXECUTOR_START"})
        _append_jsonl(out / "executor_events.jsonl", {"ts_ms": now_ms + i * 1000 + 10, "kind": "PLAN_EXECUTOR_RUN", "returncode": 0})

    rc = main(
        [
            "--output-dir",
            str(out),
            "--window-minutes",
            "30",
            "--min-loops",
            "10",
            "--max-error-rate",
            "0.05",
            "--require-live-mode",
            "--require-pause-entries-false",
        ]
    )
    assert rc == 0


def test_testnet_live_gate_fail_forbidden_category(tmp_path: Path):
    from tools.testnet_live_gate import main

    out = tmp_path / "out"
    now_ms = int(time.time() * 1000)
    _write_json(
        out / "healthcheck.json",
        {
            "ts_ms": now_ms,
            "mode": "LIVE",
            "pause_entries": False,
            "connectivity": {"ok": False, "failed_categories": ["AUTH"]},
            "api": {"probe": {"ok": True}},
        },
    )
    for i in range(10):
        _append_jsonl(out / "executor_events.jsonl", {"ts_ms": now_ms + i * 1000, "kind": "EXECUTOR_START"})
    rc = main(["--output-dir", str(out), "--window-minutes", "30", "--min-loops", "1", "--require-live-mode"])
    assert rc == 2


def test_testnet_live_gate_fail_error_rate(tmp_path: Path):
    from tools.testnet_live_gate import main

    out = tmp_path / "out"
    now_ms = int(time.time() * 1000)
    _write_json(
        out / "healthcheck.json",
        {
            "ts_ms": now_ms,
            "mode": "LIVE",
            "pause_entries": False,
            "connectivity": {"ok": True, "failed_categories": []},
            "api": {"probe": {"ok": True}},
        },
    )
    for i in range(20):
        _append_jsonl(out / "executor_events.jsonl", {"ts_ms": now_ms + i * 1000, "kind": "EXECUTOR_START"})
        _append_jsonl(out / "executor_events.jsonl", {"ts_ms": now_ms + i * 1000 + 10, "kind": "PLAN_EXECUTOR_RUN", "returncode": 1})
    rc = main(["--output-dir", str(out), "--window-minutes", "30", "--min-loops", "10", "--max-error-rate", "0.05"])
    assert rc == 2
