import json
import tempfile
import unittest
from pathlib import Path


class _FakeCli:
    def __init__(self, pages):
        self._pages = list(pages)
        self.calls = []

    def get_income_history(self, startTime, endTime, limit=1000):
        self.calls.append({"startTime": startTime, "endTime": endTime, "limit": limit})
        if not self._pages:
            return []
        return self._pages.pop(0)


class TestIncomeFetcher(unittest.TestCase):
    def test_incremental_dedupe_and_cursor(self):
        from tools.income_fetcher import fetch_income_incremental

        rows1 = [
            {"incomeType": "FUNDING_FEE", "symbol": "BTCUSDT", "asset": "USDT", "income": "1.0", "time": 1000, "tranId": 1, "tradeId": ""},
            {"incomeType": "COMMISSION", "symbol": "BTCUSDT", "asset": "USDT", "income": "-0.1", "time": 1000, "tranId": 2, "tradeId": "t1"},
            {"incomeType": "COMMISSION", "symbol": "BTCUSDT", "asset": "USDT", "income": "-0.1", "time": 1000, "tranId": 2, "tradeId": "t1"},
            {"incomeType": "REALIZED_PNL", "symbol": "BTCUSDT", "asset": "USDT", "income": "0.2", "time": 2000, "tranId": 3, "tradeId": "t2"},
        ]
        cli = _FakeCli([rows1])

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            res = fetch_income_incremental(cli, output_dir=str(out), end_ms=3000, lookback_days=1)
            self.assertTrue(res["ok"])
            ev = (out / "income_events.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(ev), 3)
            cursor = json.loads((out / "income_cursor.json").read_text(encoding="utf-8"))
            self.assertEqual(int(cursor["last_time_ms"]), 2000)
            self.assertIn("3", [str(x) for x in cursor["last_tran_ids"]])

            cli2 = _FakeCli([rows1])
            res2 = fetch_income_incremental(cli2, output_dir=str(out), end_ms=4000, lookback_days=1)
            self.assertTrue(res2["ok"])
            ev2 = (out / "income_events.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(ev2), 3)


if __name__ == "__main__":
    unittest.main()
