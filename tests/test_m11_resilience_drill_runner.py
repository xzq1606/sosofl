import unittest


class TestM11ResilienceDrillRunner(unittest.TestCase):
    def test_extract_server_local_ms_prefers_time_probe(self):
        import tools.m11_resilience_drill_runner as m11

        payload = {
            "results": [
                {"probe": "exchange_info", "sample": {"serverTime": 100, "localTime": 10}},
                {"probe": "time", "sample": {"serverTime": 200, "localTime": 20}},
            ]
        }
        server_ms, local_ms = m11._extract_server_local_ms(payload)
        self.assertEqual(server_ms, 200)
        self.assertEqual(local_ms, 20)

    def test_extract_server_local_ms_falls_back_exchange_info(self):
        import tools.m11_resilience_drill_runner as m11

        payload = {"results": [{"probe": "exchange_info", "sample": {"serverTime": 123, "localTime": 0}}]}
        server_ms, local_ms = m11._extract_server_local_ms(payload)
        self.assertEqual(server_ms, 123)
        self.assertIsNone(local_ms)
