import json
import tempfile
from pathlib import Path


def test_strategy_module_template_report_writes_candidates_and_gate():
    from tools.strategy_module_template_report import build_reports

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        rep = build_reports(str(out), "configs/strategy_module_template_policy.json")
        assert rep.get("ok") is True

        cand = Path(str(rep.get("candidates_json"))).resolve()
        gate = Path(str(rep.get("gate_report"))).resolve()
        assert cand.exists()
        assert gate.exists()

        cobj = json.loads(cand.read_text(encoding="utf-8"))
        gobj = json.loads(gate.read_text(encoding="utf-8"))
        assert int(cobj.get("ts_ms", 0)) > 0
        assert isinstance(cobj.get("results", []), list)
        assert gobj.get("schema") == "example_gate_v1"
        assert "decision_weight_mult" in gobj

