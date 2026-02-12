import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


class TestStrategyAllocationPlan(unittest.TestCase):
    def test_run_execution_plan_with_strategy_allocation_writes_attribution(self):
        import run_execution_plan

        with TemporaryDirectory() as td:
            root = Path(td)
            out_dir = root / "out"
            out_dir.mkdir(parents=True, exist_ok=True)

            trade_plan = root / "trade_plan.csv"
            trade_plan.write_text("Symbol,Weight\nBTCUSDT,0.6\nETHUSDT,0.4\n", encoding="utf-8")

            alloc = root / "alloc.json"
            alloc.write_text(
                """{
  "strategies": {"funding_carry": 0.7, "trend_hedge_gate": 0.3},
  "risk_budget": {"max_total_notional": 1500, "max_per_symbol_notional": 0}
}
""",
                encoding="utf-8",
            )

            env_backup = dict(os.environ)
            try:
                os.environ["OUTPUT_DIR"] = str(out_dir)
                os.environ["TRADE_PLAN"] = str(trade_plan)
                os.environ["TOTAL_CAPITAL_BUDGET"] = "1000"
                os.environ["LEVERAGE"] = "2"
                os.environ["STRATEGY_ALLOCATION_PATH"] = str(alloc)
                out_path = Path(run_execution_plan.main())
            finally:
                os.environ.clear()
                os.environ.update(env_backup)

            self.assertTrue(out_path.exists())
            date = out_path.stem.split("_")[-1]
            attribution = out_dir / f"strategy_allocation_{date}.json"
            self.assertTrue(attribution.exists())

            txt = out_path.read_text(encoding="utf-8")
            self.assertIn("BTCUSDT", txt)
            self.assertIn("ETHUSDT", txt)


if __name__ == "__main__":
    unittest.main()

