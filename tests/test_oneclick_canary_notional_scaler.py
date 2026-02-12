import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))


def test_oneclick_canary_notional_scaler_dry_run_outputs_json():
    import tools.oneclick_canary_notional_scaler as mod

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        os.environ["OUTPUT_DIR"] = str(out)
        (out / "decision_bundle.json").write_text(json.dumps({"decision": "GO", "action": "CONTINUE", "freeze_change": False}, ensure_ascii=False), encoding="utf-8")
        (out / "notional_scaler_report.json").write_text(json.dumps({"recommended_max_total_notional": 111}, ensure_ascii=False), encoding="utf-8")
        env_path = out / "env.phase_e"
        env_path.write_text("MAX_TOTAL_NOTIONAL=300\n", encoding="utf-8")
        override_path = out / "override.conf"
        override_path.write_text("[Service]\nEnvironment=PHASEE_PRODUCTION_GATE_PROFILE=rollout_300_canary\n", encoding="utf-8")

        rc = mod.main(["--output-dir", str(out), "--format", "json"])
        assert rc == 0
