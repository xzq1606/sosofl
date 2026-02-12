import json
import sys
import tempfile
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))


def _run_main(argv: list[str]) -> int:
    import tools.phase_e_strategy_refresh as sr

    old = list(sys.argv)
    try:
        sys.argv = argv
        return int(sr.main())
    finally:
        sys.argv = old


def test_phase_e_strategy_refresh_blocks_when_pump_fade_gate_missing():
    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        code = _run_main(["tools/phase_e_strategy_refresh.py", "--output-dir", str(out), "--publish"])
        assert code == 2
        rep = json.loads((out / "strategy_refresh_report.json").read_text(encoding="utf-8"))
        assert rep.get("failed_step") == "pump_fade_gate"
        assert "missing_pump_fade_gate_report" in (rep.get("reasons") or [])


def test_phase_e_strategy_refresh_blocks_when_pump_fade_tier_below_go():
    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "pump_fade_gate_report.json").write_text(json.dumps({"ok": True, "tier": "CAUTION"}, ensure_ascii=False), encoding="utf-8")
        code = _run_main(["tools/phase_e_strategy_refresh.py", "--output-dir", str(out), "--publish"])
        assert code == 2
        rep = json.loads((out / "strategy_refresh_report.json").read_text(encoding="utf-8"))
        assert rep.get("failed_step") == "pump_fade_gate"
        rs = rep.get("reasons") or []
        assert any(isinstance(x, str) and x.startswith("pump_fade_gate_not_ok") for x in rs)


def test_phase_e_strategy_refresh_blocks_when_pump_fade_gate_is_stale():
    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "pump_fade_gate_report.json").write_text(
            json.dumps({"ok": True, "tier": "GO", "ts_ms": 1}, ensure_ascii=False),
            encoding="utf-8",
        )
        code = _run_main(
            [
                "tools/phase_e_strategy_refresh.py",
                "--output-dir",
                str(out),
                "--publish",
                "--max-pump-fade-gate-age-sec",
                "1",
            ]
        )
        assert code == 2
        rep = json.loads((out / "strategy_refresh_report.json").read_text(encoding="utf-8"))
        assert rep.get("failed_step") == "pump_fade_gate"
        rs = rep.get("reasons") or []
        assert any(isinstance(x, str) and x.startswith("pump_fade_gate_stale") for x in rs)
