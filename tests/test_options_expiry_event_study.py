import json
import tempfile
import unittest
from pathlib import Path


class TestOptionsExpiryEventStudy(unittest.TestCase):
    def test_calendar_parse_and_product_type(self):
        from tools.options_expiry_event_study import _load_calendar, _product_type_from_symbol

        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cal.json"
            p.write_text(json.dumps({"events": [{"ts_ms": 1, "label": "x", "products": ["BTC"]}]}), encoding="utf-8")
            ev = _load_calendar(p)
            self.assertEqual(len(ev), 1)
            self.assertEqual(_product_type_from_symbol("BTC/USDT"), "BTC")
            self.assertEqual(_product_type_from_symbol("ETHUSDT"), "ETH")
            self.assertEqual(_product_type_from_symbol("SOL/USDT"), "OTHER")

    def test_aggregate_go_no_go(self):
        from tools.options_expiry_event_study import _aggregate_go_no_go

        by_symbol = [
            {
                "ok": True,
                "events": [
                    {"metrics": {"abs_return": {"ratio": 1.2, "z": 0.9}, "range": {"ratio": 1.0, "z": 0.0}}},
                    {"metrics": {"abs_return": {"ratio": 1.1, "z": 0.6}, "range": {"ratio": 1.0, "z": 0.0}}},
                ],
            }
        ]
        rep = _aggregate_go_no_go(by_symbol, ratio_go=1.05, z_go=0.5)
        self.assertTrue(bool(rep.get("go")))
