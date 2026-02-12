import json
from pathlib import Path


def test_precheck_ignores_old_large_gap(tmp_path: Path):
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "healthcheck.json").write_text("{}", encoding="utf-8")
    (run_dir / "oms_state.json").write_text("{}", encoding="utf-8")
    (run_dir / "risk_events.jsonl").write_text("{}", encoding="utf-8")
    (run_dir / "executor_events.jsonl").write_text("{}", encoding="utf-8")

    snaps = []
    snaps.append({"ts_ms": 1_000_000, "account": {"total_notional": 0.0}})
    snaps.append({"ts_ms": 1_600_000, "account": {"total_notional": 0.0}})
    snaps.append({"ts_ms": 2_200_000, "account": {"total_notional": 0.0}})
    snaps.append({"ts_ms": 100_000_000, "account": {"total_notional": 0.0}})
    snaps.append({"ts_ms": 100_060_000, "account": {"total_notional": 0.0}})
    snaps.append({"ts_ms": 100_120_000, "account": {"total_notional": 0.0}})
    (run_dir / "live_pnl_snapshot.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in snaps) + "\n", encoding="utf-8"
    )

    from tools.directional_phase_e_precheck import _coverage_and_gap, _select_recent_ts, _tail_jsonl_ts

    ts = _tail_jsonl_ts(run_dir / "live_pnl_snapshot.jsonl")
    assert max(ts) == 100_120_000
    ts_recent = _select_recent_ts(ts, window_sec=300.0, max_gap_sec=180.0)
    stat = _coverage_and_gap(ts_recent)
    assert stat["count"] >= 3
    assert stat["coverage_sec"] >= 120.0
    assert stat["max_gap_sec"] <= 180.0


def test_precheck_recent_window_anchors_start_when_sampling_is_dense(tmp_path: Path):
    run_dir = tmp_path / "run"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "healthcheck.json").write_text("{}", encoding="utf-8")
    (run_dir / "oms_state.json").write_text("{}", encoding="utf-8")
    (run_dir / "risk_events.jsonl").write_text("{}", encoding="utf-8")
    (run_dir / "executor_events.jsonl").write_text("{}", encoding="utf-8")

    snaps = []
    t = 1_000_000
    for _ in range(30):
        snaps.append({"ts_ms": t, "account": {"total_notional": 0.0}})
        t += 15_000
    (run_dir / "live_pnl_snapshot.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in snaps) + "\n", encoding="utf-8"
    )

    from tools.directional_phase_e_precheck import _coverage_and_gap, _select_recent_ts, _tail_jsonl_ts

    ts = _tail_jsonl_ts(run_dir / "live_pnl_snapshot.jsonl")
    ts_recent = _select_recent_ts(ts, window_sec=300.0, max_gap_sec=180.0)
    stat = _coverage_and_gap(ts_recent)
    assert stat["coverage_sec"] >= 300.0
