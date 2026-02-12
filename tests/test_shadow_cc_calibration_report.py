import json
import tempfile
import time
from pathlib import Path


def test_shadow_cc_calibration_suggests_thresholds():
    import tools.shadow_cc_calibration_report as cal

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        base = out / "shadow_runs" / "run_1"
        base.mkdir(parents=True, exist_ok=True)
        (base / "shadow_cc_report.json").write_text(
            json.dumps(
                {
                    "ts_ms": int(time.time() * 1000),
                    "compare": {
                        "champion": {"hhi": 0.10, "positions": 10},
                        "challenger": {"hhi": 0.12, "positions": 11},
                        "overlap": {"jaccard": 0.8},
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        rep = cal.build_report(str(out), max_reports=10)
        sug = rep.get("suggested_gate_policy") or {}
        assert "min_jaccard_go" in sug
        assert "max_hhi_delta_no_go" in sug

