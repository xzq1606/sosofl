import json
import tempfile
from pathlib import Path


def test_pump_fade_gate_ok_when_candidates_and_matrix_pass():
    from tools.pump_fade_gate import build_report

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        (out / "pump_fade_canary.csv").write_text(
            "\n".join(
                [
                    "symbol,edge_score,pump_fade_score,regime_risk_score,pump_ret,drawdown,funding_pay_rate,cost_bps_roundtrip,pump_fade_eligible,pump_fade_no_go_reason",
                    "ADA/USDT,55,80,40,0.2,0.2,0.00001,8,1,",
                    "DOT/USDT,40,60,30,0.1,0.1,0.00001,8,1,",
                    "SOL/USDT,30,50,20,0.1,0.1,0.00001,8,1,",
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
                                "symbols_with_samples": 12,
                                "test_mean_return": {"mean": 0.1, "median": 0.1},
                                "test_mean_pnl_to_dd": {"mean": 0.2, "median": 0.2},
                            },
                        },
                        {
                            "interval": "1d",
                            "universe": "top_volume",
                            "cost_bps_roundtrip": 20,
                            "aggregate": {
                                "symbols_with_samples": 12,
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

        rep = build_report(str(out), "configs/pump_fade_gate_policy.json")
        assert bool(rep.get("ok", False)) is True
        assert float(rep.get("decision_weight_mult", 0.0) or 0.0) == 1.0
        assert int(((rep.get("candidates", {}) or {}).get("eligible", 0) or 0)) >= 1


def test_pump_fade_gate_no_go_when_matrix_missing():
    from tools.pump_fade_gate import build_report

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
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
        rep = build_report(str(out), "configs/pump_fade_gate_policy.json")
        assert bool(rep.get("ok", True)) is False
        assert "missing_stability_matrix_json" in list(rep.get("reasons", []))
