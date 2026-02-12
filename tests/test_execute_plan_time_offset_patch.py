import tempfile
import unittest


class TestExecutePlanTimeOffsetPatch(unittest.TestCase):
    def test_maybe_patch_binance_timestamp_reports_offset(self):
        import binance.api
        import tools.execute_plan as tool

        orig = getattr(binance.api, "get_timestamp", None)
        try:
            class FakeCli:
                def time(self):
                    return {"serverTime": tool._utc_ms() + 2000}

            with tempfile.TemporaryDirectory() as td:
                rep = tool._maybe_patch_binance_timestamp(FakeCli(), output_dir=td, run_id=None, exec_mode="LIVE", warn_abs_ms=500)
                self.assertEqual(rep.get("ok"), True)
                self.assertEqual(rep.get("applied"), True)
                self.assertGreater(abs(int(rep.get("time_offset_ms", 0))), 500)
        finally:
            if orig is not None:
                binance.api.get_timestamp = orig


if __name__ == "__main__":
    unittest.main()

