import json
import tempfile
import unittest
from pathlib import Path


class TestDailyAttribution(unittest.TestCase):
    def test_build_daily_attribution(self):
        from tools.daily_attribution import build_daily_attribution

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            events = [
                {"kind": "INCOME_EVENT", "incomeType": "FUNDING_FEE", "symbol": "BTCUSDT", "asset": "USDT", "income": "1.0", "time": 1735689600000, "tranId": 1},
                {"kind": "INCOME_EVENT", "incomeType": "COMMISSION", "symbol": "BTCUSDT", "asset": "USDT", "income": "-0.2", "time": 1735689600001, "tranId": 2},
                {"kind": "INCOME_EVENT", "incomeType": "REALIZED_PNL", "symbol": "ETHUSDT", "asset": "USDT", "income": "0.3", "time": 1735689700000, "tranId": 3},
            ]
            with (out / "income_events.jsonl").open("w", encoding="utf-8") as f:
                for e in events:
                    f.write(json.dumps(e) + "\n")

            rep = build_daily_attribution(str(out), "2025-01-01")
            totals = rep["totals"]
            self.assertAlmostEqual(float(totals["net_income"]), 1.1, places=6)
            self.assertAlmostEqual(float(totals["funding"]), 1.0, places=6)
            self.assertAlmostEqual(float(totals["fees"]), -0.2, places=6)
            self.assertAlmostEqual(float(totals["realized_pnl"]), 0.3, places=6)


if __name__ == "__main__":
    unittest.main()

