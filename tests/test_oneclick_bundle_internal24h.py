import unittest


class TestOneclickBundleInternal24h(unittest.TestCase):
    def test_internal_only_reduce_24h_counts_patterns(self):
        import tools.oneclick_bundle as tool

        now = 1_000_000
        rows = [
            {"ts_ms": now - 1000, "new_mode": "ONLY_REDUCE", "reason": "execute_plan_missing_stop:XYZ"},
            {"ts_ms": now - 900, "new_mode": "ONLY_REDUCE", "reason": "ClientOrderId is duplicated"},
            {"ts_ms": now - 800, "new_mode": "ONLY_REDUCE", "reason": "Stop price less than zero"},
            {"ts_ms": now - 700, "new_mode": "ONLY_REDUCE", "reason": "execute_plan_missing_stop_confirm_failed:ABC"},
            {"ts_ms": now - 10, "new_mode": "ALLOW", "reason": "execute_plan_missing_stop"},
        ]
        rep = tool._internal_only_reduce_24h_summary(rows, now_ms=now, window_ms=24 * 3600 * 1000)
        self.assertEqual(rep["counts"]["execute_plan_missing_stop"], 1)
        self.assertEqual(rep["counts"]["ClientOrderId is duplicated"], 1)
        self.assertEqual(rep["counts"]["Stop price less than zero"], 1)
        self.assertEqual(rep["counts"]["execute_plan_missing_stop_confirm_failed"], 1)
        self.assertEqual(rep["total"], 4)


if __name__ == "__main__":
    unittest.main()

