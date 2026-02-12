import unittest


class TestBinanceErrorClassify(unittest.TestCase):
    def test_classify_rate_limit(self):
        from tools.binance_error_classify import classify_error

        cls = classify_error("HTTP 429 Too many requests")
        self.assertEqual(cls.category, "RATE_LIMIT")
        self.assertTrue(cls.is_retryable)

    def test_classify_ip_ban(self):
        from tools.binance_error_classify import classify_error

        cls = classify_error("HTTP 418 IP has been auto-banned")
        self.assertEqual(cls.category, "IP_BAN")
        self.assertFalse(cls.is_retryable)

    def test_classify_system_throttled(self):
        from tools.binance_error_classify import classify_error

        cls = classify_error("(-1008) Request throttled by system-level protection")
        self.assertEqual(cls.category, "SYSTEM_THROTTLED")
        self.assertTrue(cls.is_retryable)

    def test_classify_execution_unknown(self):
        from tools.binance_error_classify import classify_error

        cls = classify_error("HTTP 503 Unknown error, please check your request or try again later.")
        self.assertEqual(cls.category, "EXECUTION_UNKNOWN")

