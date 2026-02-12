import json
import sys
import tempfile
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))


def test_phase_e_pipeline_controller_runs_pump_fade_gate_when_enabled():
    import tools.phase_e_pipeline_controller as ctl

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
        (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
        (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
        (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")

        (out / "pump_fade_canary.csv").write_text(
            "\n".join(
                [
                    "symbol,edge_score,pump_fade_score,regime_risk_score,pump_ret,drawdown,funding_pay_rate,cost_bps_roundtrip,pump_fade_eligible,pump_fade_no_go_reason",
                    "ADA/USDT,55,80,40,0.2,0.2,0.00001,8,1,",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (out / "pump_fade_stability_matrix.json").write_text(
            json.dumps(
                {
                    "ts_ms": 123,
                    "schema": "pump_fade_stability_matrix_v1",
                    "inputs": {},
                    "universes": {},
                    "matrix": [
                        {
                            "interval": "4h",
                            "universe": "top_volume",
                            "cost_bps_roundtrip": 20,
                            "aggregate": {
                                "symbols_with_samples": 10,
                                "test_mean_return": {"mean": 0.1, "median": 0.1},
                                "test_mean_pnl_to_dd": {"mean": 0.2, "median": 0.2},
                            },
                        },
                        {
                            "interval": "1d",
                            "universe": "top_volume",
                            "cost_bps_roundtrip": 20,
                            "aggregate": {
                                "symbols_with_samples": 10,
                                "test_mean_return": {"mean": 0.05, "median": 0.05},
                                "test_mean_pnl_to_dd": {"mean": 0.1, "median": 0.1},
                            },
                        },
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        policy = {
            "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
            "refresh": {"enabled": False},
            "gates": {
                "alpha_canary": {"enabled": False},
                "pump_fade": {"enabled": True, "cfg": "configs/pump_fade_gate_policy.json", "write_report": True},
                "exec_quality_redline": {"enabled": False},
                "cost_deviation_redline": {"enabled": False},
                "profitability": {"enabled": False},
            },
            "contracts": {"enabled": False},
            "guardrails": {"enabled": False},
            "actions": {"pause_entries_on_no_go": True, "write_alert_on_no_go": True},
            "upgrade": {"enabled": False},
        }
        rep = ctl.build_pipeline_report(out, policy, apply=False)
        assert bool(rep.get("ok", False)) is True
        assert Path(out / "pump_fade_gate_report.json").exists()


def test_phase_e_pipeline_controller_blocks_upgrade_on_squeeze_high_risk():
    import tools.phase_e_pipeline_controller as ctl

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
        (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
        (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
        (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")

        (out / "pump_fade_canary.csv").write_text(
            "\n".join(
                [
                    "symbol,edge_score,pump_fade_score,regime_risk_score,pump_ret,drawdown,funding_pay_rate,cost_bps_roundtrip,pump_fade_eligible,pump_fade_no_go_reason",
                    "ADA/USDT,55,80,40,0.2,0.2,0.00001,8,0,not_eligible",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (out / "pump_fade_stability_matrix.json").write_text(json.dumps({"ts_ms": 123, "matrix": []}, ensure_ascii=False), encoding="utf-8")

        policy = {
            "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
            "refresh": {"enabled": False},
            "gates": {
                "alpha_canary": {"enabled": False},
                "pump_fade": {"enabled": True, "enforce": False, "cfg": "configs/pump_fade_gate_policy.json", "write_report": True},
                "exec_quality_redline": {"enabled": False},
                "cost_deviation_redline": {"enabled": False},
                "profitability": {"enabled": False},
            },
            "contracts": {"enabled": False},
            "guardrails": {"enabled": False},
            "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
            "upgrade": {"enabled": False},
        }
        rep = ctl.build_pipeline_report(out, policy, apply=False)
        acts = rep.get("suggested_actions", [])
        assert any(
            isinstance(a, dict)
            and str(a.get("action", "") or "") == "DO_NOT_UPGRADE"
            and str(a.get("reason", "") or "").startswith("squeeze_risk:HIGH_RISK")
            for a in acts
        )


def test_phase_e_pipeline_controller_holds_upgrade_when_slippage_eats_profit():
    import tools.phase_e_pipeline_controller as ctl

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
        (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
        (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
        (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")
        (out / "live_pnl_daily.csv").write_text(
            "\n".join(
                [
                    "date,net_income",
                    "2026-01-01,0.20",
                    "2026-01-02,0.20",
                    "2026-01-03,0.20",
                    "2026-01-04,0.20",
                    "2026-01-05,0.20",
                    "2026-01-06,0.20",
                    "2026-01-07,0.20",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (out / "daily_attribution.json").write_text(
            json.dumps(
                {
                    "ok": True,
                    "ts_ms": 123,
                    "output_dir": str(out).replace("\\", "/"),
                    "date": "2026-01-07",
                    "totals": {"net_income": 1.4},
                    "coverage": {"abs_income_symbol_ratio": 0.9},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (out / "cost_deviation_report.json").write_text(
            json.dumps(
                {
                    "ok": True,
                    "ts_ms": 123,
                    "date": "2026-01-07",
                    "inputs": {"trade_notional_usdt": 10000.0},
                    "observed": {"adverse_slippage_bps_mean": 5.0},
                    "deviation": {},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        m14_cfg = out / "m14_acceptance_test.json"
        m14_cfg.write_text(
            json.dumps(
                {"window_days": 7, "min_days_covered": 1, "min_sum_net_income": -999999.0, "max_drawdown_abs": 1e18},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        policy = {
            "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
            "refresh": {"enabled": False},
            "gates": {
                "profitability": {"enabled": True, "cfg": str(m14_cfg)},
                "pump_fade": {"enabled": False},
                "alpha_canary": {"enabled": False},
                "exec_quality_redline": {"enabled": False},
                "cost_deviation_redline": {"enabled": False},
            },
            "contracts": {"enabled": False},
            "guardrails": {"enabled": False},
            "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
            "upgrade": {"enabled": False},
        }
        rep = ctl.build_pipeline_report(out, policy, apply=False)
        acts = rep.get("suggested_actions", [])
        assert any(
            isinstance(a, dict)
            and str(a.get("action", "") or "") == "HOLD_UPGRADE"
            and str(a.get("reason", "") or "") == "profitability:NET_AFTER_SLIPPAGE_NEG"
            for a in acts
        )
        assert any(
            isinstance(a, dict)
            and str(a.get("action", "") or "") == "REDUCE_TURNOVER"
            and str(a.get("reason", "") or "").startswith("profitability_driver:SLIPPAGE")
            for a in acts
        )
