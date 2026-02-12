import json
import os
import tempfile
from pathlib import Path

import pandas as pd


def test_execution_plan_tags_pump_fade_strategy_when_eligible_and_missing_strategy():
    import run_execution_plan

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        trade_plan = out / "trade_plan.csv"
        daily_ins = out / "daily_ins.csv"
        candidates = out / "pump_fade_canary.csv"

        trade_plan.write_text("Symbol,Weight\nADA/USDT,1.0\n", encoding="utf-8")
        daily_ins.write_text("Symbol,MakerProbThreshold\nADA/USDT,0.6\n", encoding="utf-8")
        candidates.write_text(
            "\n".join(
                [
                    "symbol,edge_score,pump_fade_score,regime_risk_score,pump_ret,drawdown,funding_pay_rate,cost_bps_roundtrip,pump_fade_eligible,pump_fade_no_go_reason",
                    "ADA/USDT,55,80,40,0.2,0.2,0.00001,8,1,",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        (out / "pump_fade_gate_report.json").write_text(json.dumps({"ok": True, "decision_weight_mult": 0.5}, ensure_ascii=False), encoding="utf-8")

        env0 = dict(os.environ)
        try:
            os.environ["OUTPUT_DIR"] = str(out).replace("\\", "/")
            os.environ["TRADE_PLAN"] = str(trade_plan).replace("\\", "/")
            os.environ["DAILY_INSTRUCTIONS"] = str(daily_ins).replace("\\", "/")
            os.environ["PUMP_FADE_CANDIDATES_CSV"] = str(candidates).replace("\\", "/")
            os.environ["TOTAL_CAPITAL_BUDGET"] = "10000"
            os.environ["LEVERAGE"] = "1"
            os.environ["EXECUTOR_MODE"] = "dry_run"

            p = run_execution_plan.main()
            df = pd.read_csv(p)
        finally:
            os.environ.clear()
            os.environ.update(env0)

        assert "Strategy" in df.columns
        assert str(df.iloc[0]["Strategy"]).strip().lower() == "pump_fade"
        assert float(df.iloc[0]["PumpFadeAppliedWeightMult"]) == 0.5
        assert float(df.iloc[0]["Weight"]) == 0.5

