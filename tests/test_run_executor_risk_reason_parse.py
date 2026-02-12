import unittest


class TestRunExecutorRiskReasonParse(unittest.TestCase):
    def test_parse_execute_plan_missing_stop_extracts_symbol_and_code(self):
        import run_executor as rex

        raw = "execute_plan_missing_stop:BTCUSDT:(400, -4006, 'Stop price less than zero.', {'foo': 'bar'})"
        out = rex._parse_ops_pause_reason(raw)
        self.assertEqual(out.get("reason_code"), "EXECUTE_PLAN_MISSING_STOP")
        det = out.get("reason_detail") or {}
        self.assertEqual(det.get("symbol"), "BTCUSDT")
        self.assertEqual(det.get("binance_http_status"), 400)
        self.assertEqual(det.get("binance_code"), -4006)
        self.assertIn("Stop price less than zero", str(det.get("binance_msg", "")))

    def test_parse_execute_plan_confirm_failed_extracts_symbol(self):
        import run_executor as rex

        raw = "execute_plan_missing_stop_confirm_failed:ETHUSDT:query_failed"
        out = rex._parse_ops_pause_reason(raw)
        self.assertEqual(out.get("reason_code"), "EXECUTE_PLAN_MISSING_STOP_CONFIRM_FAILED")
        det = out.get("reason_detail") or {}
        self.assertEqual(det.get("symbol"), "ETHUSDT")


if __name__ == "__main__":
    unittest.main()

