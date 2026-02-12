import json
import sys
import tempfile
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))


def test_phase_e_pipeline_controller_profitability_driver_funding_suggests_reduce_position_size():
    import tools.phase_e_pipeline_controller as ctl

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
        (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
        (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
        (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")
        (out / "live_pnl_daily.csv").write_text("date,net_income\n2026-01-01,1\n", encoding="utf-8")
        (out / "income_events.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"time": 1767225600000, "incomeType": "FUNDING_FEE", "income": -20.0, "symbol": "BTCUSDT"}, ensure_ascii=False),
                    json.dumps({"time": 1767225600000, "incomeType": "COMMISSION", "income": -1.0, "symbol": "BTCUSDT"}, ensure_ascii=False),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (out / "daily_attribution.json").write_text(json.dumps({"date": "2026-01-01", "coverage": {"abs_income_symbol_ratio": 1.0}}, ensure_ascii=False), encoding="utf-8")
        (out / "cost_deviation_report.json").write_text(
            json.dumps({"date": "2026-01-01", "inputs": {"trade_notional_usdt": 10000.0}, "observed": {"adverse_slippage_bps_mean": 0.1}, "deviation": {}}, ensure_ascii=False),
            encoding="utf-8",
        )
        m14_cfg = out / "m14_cfg.json"
        m14_cfg.write_text(json.dumps({"window_days": 1, "min_days_covered": 1, "min_sum_funding_usdt": 0.0}, ensure_ascii=False), encoding="utf-8")

        policy = {
            "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
            "refresh": {"enabled": False},
            "gates": {
                "profitability": {"enabled": True, "cfg": str(m14_cfg)},
                "pump_fade": {"enabled": False},
                "tail_risk": {"enabled": False},
                "alpha_canary": {"enabled": False},
                "exec_quality_redline": {"enabled": False},
                "cost_deviation_redline": {"enabled": False},
                "notional_scaler": {"enabled": False},
            },
            "contracts": {"enabled": False},
            "guardrails": {"enabled": False},
            "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
            "upgrade": {"enabled": False},
        }
        rep = ctl.build_pipeline_report(out, policy, apply=False)
        acts = rep.get("suggested_actions", [])
        assert any(isinstance(a, dict) and a.get("action") == "HOLD_UPGRADE" and str(a.get("reason", "")).startswith("profitability:") for a in acts)
        assert any(isinstance(a, dict) and a.get("action") == "REDUCE_POSITION_SIZE" and a.get("reason") == "profitability_driver:FUNDING" for a in acts)
