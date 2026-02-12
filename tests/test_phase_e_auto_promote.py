import json
import os
import tempfile
import time
from pathlib import Path


def test_auto_promote_blocked_without_decision_bundle():
    import tools.phase_e_auto_promote as ap

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        rep = ap.run(output_dir=out, cfg={"required_consecutive": 1, "execute": False})
        assert rep.get("status") == "BLOCKED"


def test_auto_promote_writes_champion_override_when_ready_and_allowed():
    import tools.phase_e_auto_promote as ap

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        now_ms = int(time.time() * 1000)
        (out / "decision_bundle.json").write_text(
            json.dumps({"decision": "GO", "action": "CONTINUE", "freeze_change": False}, ensure_ascii=False),
            encoding="utf-8",
        )
        (out / "shadow_cc_latest.json").write_text(
            json.dumps(
                {
                    "ts_ms": now_ms,
                    "ok": True,
                    "shadow_dir": str(out / "shadow_runs" / "run_x"),
                    "shadow_cc_report": str(out / "shadow_runs" / "run_x" / "shadow_cc_report.json"),
                    "challenger_inputs": {"screening_cfg": "configs/strategy_screening_policy_live.json", "max_positions": 10},
                    "brief": {
                        "jaccard": 0.9,
                        "champion_hhi": 0.12,
                        "challenger_hhi": 0.13,
                        "champion_positions": 10,
                        "challenger_positions": 10,
                        "intersection": 9,
                        "union": 10,
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        env0 = dict(os.environ)
        try:
            os.environ["PHASEE_ALLOW_AUTO_PROMOTE"] = "1"
            rep = ap.run(output_dir=out, cfg={"required_consecutive": 1, "execute": True})
            assert rep.get("status") in {"READY", "HOLD", "BLOCKED"}
            ov = out / "champion_strategy_override.json"
            assert ov.exists()
            obj = json.loads(ov.read_text(encoding="utf-8"))
            assert obj.get("enabled") is True
        finally:
            os.environ.clear()
            os.environ.update(env0)

