import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))


def test_notional_scaler_reduces_when_squeeze_caution_and_net_after_slip_negative(monkeypatch):
    import tools.notional_scaler_report as mod

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "pump_fade_gate_report.json").write_text(json.dumps({"tier": "CAUTION"}, ensure_ascii=False), encoding="utf-8")
        (out / "tail_risk_gate_report.json").write_text(json.dumps({"tier": "GO"}, ensure_ascii=False), encoding="utf-8")
        (out / "m14_profitability_report.json").write_text(json.dumps({"sum_net_income": 1.0, "max_drawdown_abs": 0.0}, ensure_ascii=False), encoding="utf-8")
        (out / "cost_deviation_report.json").write_text(
            json.dumps({"inputs": {"trade_notional_usdt": 10000.0}, "observed": {"adverse_slippage_bps_mean": 5.0}}, ensure_ascii=False),
            encoding="utf-8",
        )

        cfg = out / "cfg.json"
        cfg.write_text(json.dumps({"profitability": {"min_net_after_slippage_usdt": 0.0}}, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setenv("MAX_TOTAL_NOTIONAL", "300")
        rep = mod.build_report(str(out), str(cfg))
        assert rep.get("status") == "REDUCE"
        assert rep.get("scaler") == 0.5
        assert rep.get("recommended_max_total_notional") == 150.0
        acts = rep.get("suggested_actions", [])
        assert any(isinstance(a, dict) and a.get("action") == "REDUCE_NOTIONAL" for a in acts)
