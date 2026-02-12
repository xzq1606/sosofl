import json
from pathlib import Path


def test_m16_blocks_upgrade_when_exec_samples_too_small(tmp_path: Path):
    import tools.m16_phase_e_upgrade_gate as m

    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    (out / "daily_reports").mkdir(parents=True, exist_ok=True)
    date = "20260202"
    (out / "daily_reports" / f"m5_exec_quality_report_{date}.json").write_text(
        json.dumps({"counts": {"orders": 1}, "adverse_slippage_bps": {"mean": 0.0}}, ensure_ascii=False), encoding="utf-8"
    )
    (out / "executor_events.jsonl").write_text(json.dumps({"ts_ms": 1, "kind": "ORDER_FINAL_STATE"}) + "\n", encoding="utf-8")
    cfg = {"exec_quality": {"error_rate_cap": 1.0, "slippage_mean_bps_cap": 999.0, "min_exec_samples": 10}}
    ok, detail, reasons = m._check_exec_quality(out, date, cfg, window=(0, 10_000))
    assert ok is False
    assert detail["metrics"]["exec_samples"] < 10
    assert any("exec_samples=" in r for r in reasons)

