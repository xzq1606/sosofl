import json
import tempfile
from pathlib import Path


def test_shadow_cc_gate_skip_when_missing_latest():
    import tools.shadow_cc_gate as gate

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        rep = gate.build_report(str(out))
        assert rep.get("tier") == "SKIP"
        assert rep.get("ok") is None


def test_shadow_cc_gate_no_go_on_low_jaccard():
    import tools.shadow_cc_gate as gate

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "shadow_cc_latest.json").write_text(
            json.dumps(
                {
                    "ts_ms": 9999999999999,
                    "ok": True,
                    "shadow_dir": "x",
                    "shadow_cc_report": "y",
                    "brief": {"jaccard": 0.1, "champion_hhi": 0.2, "challenger_hhi": 0.2, "champion_positions": 10, "challenger_positions": 10},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        rep = gate.build_report(str(out), cfg_path="configs/shadow_cc_gate_policy.json")
        assert rep.get("tier") == "NO_GO"
        assert rep.get("ok") is False

