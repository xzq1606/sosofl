import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


class TestStrategyAllocationTwoLayer(unittest.TestCase):
    def test_two_layer_allocation_exclusive_assigns_pump_fade_symbols(self):
        import run_execution_plan

        with TemporaryDirectory() as td:
            root = Path(td)
            out_dir = root / "out"
            out_dir.mkdir(parents=True, exist_ok=True)

            trade_plan = root / "trade_plan.csv"
            trade_plan.write_text("Symbol,Weight\nAAAUSDT,0.5\nBBBUSDT,0.3\nCCCUSDT,0.2\n", encoding="utf-8")

            (out_dir / "pump_fade_canary.csv").write_text("Symbol,PumpFadeEligible\nAAAUSDT,1\n", encoding="utf-8")

            alloc = root / "alloc.json"
            alloc.write_text(
                """{
  "strategies": {"core": 0.8, "pump_fade": 0.2},
  "exclusive_assignment": true,
  "strategy_order": ["pump_fade", "core"],
  "strategy_symbol_filters": {"pump_fade": {"require_col_gte": {"PumpFadeEligible": 1}}}
}
""",
                encoding="utf-8",
            )

            env_backup = dict(os.environ)
            try:
                os.environ["OUTPUT_DIR"] = str(out_dir)
                os.environ["TRADE_PLAN"] = str(trade_plan)
                os.environ["TOTAL_CAPITAL_BUDGET"] = "1000"
                os.environ["LEVERAGE"] = "1"
                os.environ["STRATEGY_ALLOCATION_PATH"] = str(alloc)
                out_path = Path(run_execution_plan.main())
            finally:
                os.environ.clear()
                os.environ.update(env_backup)

            self.assertTrue(out_path.exists())
            txt = out_path.read_text(encoding="utf-8")
            self.assertIn("AAAUSDT", txt)
            self.assertIn("BBBUSDT", txt)
            self.assertIn("CCCUSDT", txt)

            rows = [r for r in txt.splitlines() if r.strip()]
            header = rows[0].split(",")
            idx_sym = header.index("Symbol")
            idx_strat = header.index("Strategy")
            idx_w = header.index("Weight")
            parsed = []
            for ln in rows[1:]:
                cols = ln.split(",")
                parsed.append({"Symbol": cols[idx_sym], "Strategy": cols[idx_strat], "Weight": float(cols[idx_w])})

            strat_by_sym = {r["Symbol"]: r["Strategy"] for r in parsed}
            self.assertEqual(strat_by_sym.get("AAAUSDT"), "pump_fade")
            self.assertEqual(strat_by_sym.get("BBBUSDT"), "core")
            self.assertEqual(strat_by_sym.get("CCCUSDT"), "core")

            w_by_sym = {r["Symbol"]: r["Weight"] for r in parsed}
            self.assertAlmostEqual(w_by_sym.get("AAAUSDT", 0.0), 0.2, places=6)
            self.assertAlmostEqual(w_by_sym.get("BBBUSDT", 0.0), 0.48, places=6)
            self.assertAlmostEqual(w_by_sym.get("CCCUSDT", 0.0), 0.32, places=6)


if __name__ == "__main__":
    unittest.main()
