import tempfile
import unittest
from pathlib import Path


class TestResearchTrendshortMinimal(unittest.TestCase):
    def test_symbols_from_cfg(self):
        from tools.research_trendshort_minimal import _symbols_from_cfg

        self.assertEqual(_symbols_from_cfg({"symbols": ["BTC/USDT", ""]}), ["BTC/USDT"])
        self.assertEqual(_symbols_from_cfg({"symbols": "BTC/USDT,ETH/USDT"}), ["BTC/USDT", "ETH/USDT"])


    def test_writes_report(self):
        from tools.research_trendshort_minimal import run_one

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cfg = {"symbols": ["BTC/USDT"], "offline": True, "days": 1, "interval": "1h"}
            rep = run_one(root, cfg, "r1")
            self.assertEqual(rep.get("kind"), "TREND_SHORT_RESEARCH_BACKTEST")
            self.assertTrue((root / "research_runs" / "r1" / "backtest_report.json").exists())

