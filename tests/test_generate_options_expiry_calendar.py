import unittest
from datetime import datetime, timezone


class TestGenerateOptionsExpiryCalendar(unittest.TestCase):
    def test_calendar_monotonic(self):
        from tools.generate_options_expiry_calendar import build_calendar

        cal = build_calendar(start_utc=datetime(2026, 1, 1, tzinfo=timezone.utc), weeks=4, months=2, products=("BTC", "ETH"))
        xs = cal.get("events", [])
        self.assertTrue(isinstance(xs, list))
        ts = [int(x.get("ts_ms")) for x in xs]
        self.assertEqual(ts, sorted(ts))
        self.assertTrue(len(ts) >= 4)

