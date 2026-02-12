import json
import sys
import tempfile
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))


def test_phase_e_canary_rehearsal_report_detects_exec_after_marker():
    import tools.phase_e_canary_rehearsal_report as mod

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "canary_rollouts" / "run_20260101_000000").mkdir(parents=True, exist_ok=True)
        (out / "canary_rollouts" / "run_20260101_000000" / "canary_rollout_report.json").write_text(json.dumps({"ts_ms": 1000}, ensure_ascii=False), encoding="utf-8")
        (out / "phase_e_env_change_marker.json").write_text(json.dumps({"ts_ms": 2000}, ensure_ascii=False), encoding="utf-8")
        (out / "execute_plan_result.json").write_text(json.dumps({"ts_ms": 3000}, ensure_ascii=False), encoding="utf-8")
        rep = mod.build_report(str(out))
        assert rep.get("ok") is True
