import unittest


class TestExecutePlanStopMatcher(unittest.TestCase):
    def test_find_matching_stop_algo_order_matches_by_side_price_reduceonly_status(self):
        import tools.execute_plan as tool

        oo = [
            {"type": "LIMIT", "side": "SELL", "reduceOnly": True, "algoStatus": "NEW", "triggerPrice": "1.0"},
            {"type": "STOP_MARKET", "side": "SELL", "reduceOnly": False, "algoStatus": "NEW", "triggerPrice": "1.0"},
            {"type": "STOP_MARKET", "side": "BUY", "reduceOnly": True, "algoStatus": "NEW", "triggerPrice": "1.0"},
            {"type": "STOP_MARKET", "side": "SELL", "reduceOnly": True, "algoStatus": "CANCELED", "triggerPrice": "1.0"},
            {"type": "STOP_MARKET", "side": "SELL", "reduceOnly": True, "algoStatus": "NEW", "triggerPrice": "1.0009", "clientAlgoId": "ok"},
        ]
        got = tool._find_matching_stop_algo_order(oo, desired_stop_side="SELL", desired_stop_price_s="1.0010", tick=0.001)
        self.assertIsInstance(got, dict)
        self.assertEqual(got.get("clientAlgoId"), "ok")

    def test_find_matching_stop_algo_order_returns_none_when_no_match(self):
        import tools.execute_plan as tool

        oo = [{"type": "STOP_MARKET", "side": "SELL", "reduceOnly": True, "algoStatus": "CANCELED", "triggerPrice": "1.0"}]
        got = tool._find_matching_stop_algo_order(oo, desired_stop_side="SELL", desired_stop_price_s="1.0", tick=0.001)
        self.assertIsNone(got)


if __name__ == "__main__":
    unittest.main()

