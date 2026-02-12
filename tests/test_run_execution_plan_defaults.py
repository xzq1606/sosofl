import os
import tempfile
from pathlib import Path

import pandas as pd


def test_run_execution_plan_sets_strategy_core_when_missing():
    import run_execution_plan as rep

    with tempfile.TemporaryDirectory() as d:
        out_dir = Path(d)
        plan = out_dir / "plan.csv"
        pd.DataFrame([{"symbol": "BTCUSDT", "weight": 0.5}]).to_csv(plan, index=False)

        env0 = dict(os.environ)
        try:
            os.environ["OUTPUT_DIR"] = str(out_dir)
            os.environ["TRADE_PLAN"] = str(plan)
            os.environ.pop("DAILY_INSTRUCTIONS", None)
            os.environ["TOTAL_CAPITAL_BUDGET"] = "1000"
            os.environ["LEVERAGE"] = "1"
            os.environ["EXECUTOR_MODE"] = "live   "
            out_path = Path(rep.main())
            assert out_path.exists()
            df = pd.read_csv(out_path)
            assert df.loc[0, "Symbol"] == "BTCUSDT"
            assert df.loc[0, "Strategy"] == "core"
            assert df.loc[0, "Mode"] == "LIVE"
            assert (out_dir / "execution_plan_latest.csv").exists()
            assert (out_dir / "execution_plan_latest.json").exists()
        finally:
            os.environ.clear()
            os.environ.update(env0)


def test_run_execution_plan_drops_invalid_symbols():
    import run_execution_plan as rep

    with tempfile.TemporaryDirectory() as d:
        out_dir = Path(d)
        plan = out_dir / "plan.csv"
        pd.DataFrame([{"symbol": "我踏马来了/USDT", "weight": 1.0}]).to_csv(plan, index=False)

        env0 = dict(os.environ)
        try:
            os.environ["OUTPUT_DIR"] = str(out_dir)
            os.environ["TRADE_PLAN"] = str(plan)
            os.environ["TOTAL_CAPITAL_BUDGET"] = "1000"
            os.environ["LEVERAGE"] = "1"
            os.environ["EXECUTOR_MODE"] = "dry_run"
            out_path = Path(rep.main())
            df = pd.read_csv(out_path)
            assert df.empty
            meta = (out_dir / "execution_plan_latest.json").read_text(encoding="utf-8")
            assert "dropped_symbols_count" in meta
        finally:
            os.environ.clear()
            os.environ.update(env0)


def test_run_execution_plan_renormalizes_weights_after_drop():
    import run_execution_plan as rep

    with tempfile.TemporaryDirectory() as d:
        out_dir = Path(d)
        plan = out_dir / "plan.csv"
        pd.DataFrame(
            [
                {"symbol": "BCHUSDT", "weight": 0.5},
                {"symbol": "我踏马来了/USDT", "weight": 0.5},
            ]
        ).to_csv(plan, index=False)

        env0 = dict(os.environ)
        try:
            os.environ["OUTPUT_DIR"] = str(out_dir)
            os.environ["TRADE_PLAN"] = str(plan)
            os.environ["TOTAL_CAPITAL_BUDGET"] = "1000"
            os.environ["LEVERAGE"] = "1"
            os.environ["EXECUTOR_MODE"] = "dry_run"
            out_path = Path(rep.main())
            df = pd.read_csv(out_path)
            assert df.shape[0] == 1
            assert df.loc[0, "Symbol"] == "BCHUSDT"
            assert abs(float(df.loc[0, "Weight"]) - 1.0) < 1e-9
        finally:
            os.environ.clear()
            os.environ.update(env0)
