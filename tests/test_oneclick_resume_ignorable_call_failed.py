import unittest


class TestOneclickResumeIgnorableCallFailed(unittest.TestCase):
    def test_ignores_order_not_exist_query(self):
        from tools.oneclick_resume import _is_ignorable_call_failed

        ev = {
            "kind": "BINANCE_CALL_FAILED",
            "name": "algo_order_query",
            "breaker_key": "order_read",
            "error": "(400, -2013, 'Order does not exist.', {})",
        }
        self.assertTrue(_is_ignorable_call_failed(ev))

    def test_ignores_unknown_order_cancel(self):
        from tools.oneclick_resume import _is_ignorable_call_failed

        ev = {
            "kind": "BINANCE_CALL_FAILED",
            "name": "algo_order_cancel",
            "breaker_key": "order_write",
            "error": "(400, -2011, 'Unknown order sent.', {})",
        }
        self.assertTrue(_is_ignorable_call_failed(ev))


if __name__ == "__main__":
    unittest.main()

