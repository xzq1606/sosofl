import tempfile
import unittest
from pathlib import Path


class TestRunExecutorPnl(unittest.TestCase):
    def test_compute_account_from_position_risk(self):
        from run_executor import _compute_account_from_position_risk

        pos = [
            {"symbol": "BTCUSDT", "positionAmt": "0", "notional": "0", "unRealizedProfit": "0"},
            {"symbol": "ETHUSDT", "positionAmt": "2", "notional": "1000", "unRealizedProfit": "3.5"},
            {"symbol": "XRPUSDT", "positionAmt": "-1", "notional": "-200", "unRealizedProfit": "-0.2"},
        ]
        acc = _compute_account_from_position_risk(pos)
        self.assertEqual(acc["positions_count"], 2)
        self.assertAlmostEqual(acc["total_notional"], 1200.0, places=6)
        self.assertAlmostEqual(acc["total_unrealized_pnl"], 3.3, places=6)

    def test_compute_income_from_history(self):
        from run_executor import _compute_income_from_history

        rows = [
            {"incomeType": "FUNDING_FEE", "income": "1.25"},
            {"incomeType": "COMMISSION", "income": "-0.10"},
            {"incomeType": "REALIZED_PNL", "income": "0.30"},
            {"incomeType": "TRANSFER", "income": "999"},
        ]
        inc = _compute_income_from_history(rows)
        self.assertAlmostEqual(inc["funding"], 1.25, places=6)
        self.assertAlmostEqual(inc["fees"], -0.10, places=6)
        self.assertAlmostEqual(inc["realized_pnl"], 0.30, places=6)
        self.assertAlmostEqual(inc["net_income"], 1.45, places=6)

    def test_upsert_daily_income_and_sum(self):
        from run_executor import _sum_daily_income, _upsert_daily_income

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "live_pnl_daily.csv"
            _upsert_daily_income(p, "2026-01-18", 1.0)
            _upsert_daily_income(p, "2026-01-19", -0.5)
            _upsert_daily_income(p, "2026-01-18", 2.0)
            self.assertAlmostEqual(_sum_daily_income(p), 1.5, places=6)


if __name__ == "__main__":
    unittest.main()

