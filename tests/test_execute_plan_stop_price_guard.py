import unittest


class TestExecutePlanStopPriceGuard(unittest.TestCase):
    def test_safe_stop_price_s_never_nonpositive_even_with_huge_bps(self):
        import tools.execute_plan as tool

        filters = {"PRICE_FILTER": {"tickSize": "0.1"}}
        px_s, tick, bps = tool._safe_stop_price_s(100.0, desired_stop_side="SELL", stop_bps=20000.0, filters=filters)
        self.assertGreater(float(px_s), 0.0)
        self.assertEqual(tick, 0.1)
        self.assertLess(bps, 10000.0)

    def test_safe_stop_price_s_handles_negative_bps(self):
        import tools.execute_plan as tool

        filters = {"PRICE_FILTER": {"tickSize": "0.01"}}
        px_s1, _, b1 = tool._safe_stop_price_s(100.0, desired_stop_side="SELL", stop_bps=-50.0, filters=filters)
        px_s2, _, b2 = tool._safe_stop_price_s(100.0, desired_stop_side="SELL", stop_bps=50.0, filters=filters)
        self.assertEqual(b1, b2)
        self.assertEqual(px_s1, px_s2)


if __name__ == "__main__":
    unittest.main()

