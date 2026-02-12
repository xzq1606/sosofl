import unittest


class TestOneclickBundleConnectivity(unittest.TestCase):
    def test_binance_connectivity_brief_extracts_failed_probe(self):
        import tools.oneclick_bundle as tool

        ev = {
            "ts_ms": 1,
            "kind": "BINANCE_CONNECTIVITY",
            "ok": False,
            "results": [
                {"probe": "time", "ok": False, "ms": 12, "error": "boom", "class": {"category": "NETWORK", "hint": "timeout"}},
                {"probe": "ticker_price", "ok": True, "ms": 1, "sample": {"symbol": "BTCUSDT", "price": "1"}},
            ],
        }
        b = tool._binance_connectivity_brief(ev)
        self.assertEqual(b.get("ok"), False)
        self.assertEqual(b.get("failed_probe"), "time")
        self.assertEqual(b.get("failed_category"), "NETWORK")

    def test_bundle_blockers_include_connectivity_when_paused(self):
        import tools.oneclick_bundle as tool

        status = {
            "status": {"pause_entries": True, "ops_pause_reason": "connectivity_failed"},
            "evidence": {"binance_connectivity": {"ok": False, "failed_probe": "time", "failed_category": "NETWORK"}},
        }
        blockers = tool._bundle_blockers(conclude={}, resume={}, day0={}, stop={}, status=status)
        self.assertIn("connectivity:fail:time:NETWORK", blockers)


if __name__ == "__main__":
    unittest.main()

