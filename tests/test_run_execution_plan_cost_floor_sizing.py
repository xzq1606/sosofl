import json
import tempfile
import unittest
from pathlib import Path


class TestRunExecutionPlanCostFloorSizing(unittest.TestCase):
    def test_cost_floor_sizing_applied_when_enabled(self):
        import os

        import pandas as pd

        import run_execution_plan as rep

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            out = root / "out"
            out.mkdir(parents=True, exist_ok=True)
            trade_plan = root / "plan.csv"
            pd.DataFrame([{"Symbol": "BTCUSDT", "Weight": 1.0, "Strategy": "core"}]).to_csv(trade_plan.as_posix(), index=False)
            (out / "effective_cost_floor_report.json").write_text(
                json.dumps({"effective_cost_floor_bps": 12.0, "thresholds": {"warn_bps": 8.0, "critical_bps": 12.0}, "sizing": {"min_mult": 0.25, "size_mult": 0.25}}, ensure_ascii=False),
                encoding="utf-8",
            )

            old = dict(os.environ)
            try:
                os.environ["OUTPUT_DIR"] = out.as_posix()
                os.environ["TRADE_PLAN"] = trade_plan.as_posix()
                os.environ["TOTAL_CAPITAL_BUDGET"] = "10000"
                os.environ["LEVERAGE"] = "1.0"
                os.environ["APPLY_EFFECTIVE_COST_FLOOR_SIZING"] = "1"
                rep.main()
                latest = json.loads((out / "execution_plan_latest.json").read_text(encoding="utf-8"))
                df = pd.read_csv(str(latest["daily_path"]))
                self.assertAlmostEqual(float(df.loc[0, "Capital"]), 2500.0, places=6)
                self.assertTrue((out / "execution_plan_sizing.json").exists())
            finally:
                os.environ.clear()
                os.environ.update(old)
