import os
import unittest
from unittest.mock import patch


class _FakeUMClient:
    def __init__(self, interval_ms: int):
        self.interval_ms = int(interval_ms)
        self.klines_calls: list[dict] = []

    def klines(self, symbol: str, interval: str, startTime: int, endTime: int, limit: int):
        self.klines_calls.append(
            {"symbol": symbol, "interval": interval, "startTime": int(startTime), "endTime": int(endTime), "limit": int(limit)}
        )
        start = int(startTime)
        end = int(endTime)
        if start >= end:
            return []
        out = []
        cur = start
        for _ in range(int(limit)):
            if cur >= end:
                break
            open_time = cur
            close = 100.0
            out.append([open_time, "0", "0", "0", str(close), "0", open_time + self.interval_ms - 1])
            cur += self.interval_ms
        return out

    def funding_rate(self, *args, **kwargs):
        return []


class TestBinanceDataFeedPagination(unittest.TestCase):
    def test_fetch_history_sdk_paginates_over_1500_bars(self):
        from src.core.data_feed import BinanceDataFeed

        old_env = dict(os.environ)
        try:
            os.environ["DISABLE_FUNDING"] = "1"
            os.environ.pop("BINANCE_OFFLINE", None)
            interval_ms = 60 * 60 * 1000
            fake = _FakeUMClient(interval_ms=interval_ms)
            feed = BinanceDataFeed()
            feed.client = fake
            with patch("src.core.data_feed.time.time", return_value=1_000_000.0):
                out = feed.fetch_history_sdk("BTC/USDT", days=90, interval="1h")
            self.assertGreater(len(fake.klines_calls), 1)
            self.assertEqual(len(out), 90 * 24)
            self.assertEqual(out[0].timestamp, int(1_000_000.0 * 1000) - 90 * 24 * 3600 * 1000)
        finally:
            os.environ.clear()
            os.environ.update(old_env)


if __name__ == "__main__":
    unittest.main()
