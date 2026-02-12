import json
import tempfile
import unittest
from pathlib import Path


class TestStrategyScreeningReport(unittest.TestCase):
    def test_build_report_offline(self):
        from src.core.models import MarketData
        from src.core import data_feed
        from tools.strategy_screening_report import build_report

        old = data_feed.BinanceDataFeed.fetch_history_sdk

        def fake_fetch(self, symbol: str, days: int = 90, interval: str = "1h"):
            xs = []
            ts = 1000
            px = 100.0
            for i in range(300):
                px *= 0.999
                xs.append(MarketData(timestamp=ts, symbol=symbol, spot_price=px, perp_price=px, perp_high=px, perp_low=px, perp_close=px, funding_rate=0.0))
                ts += 3600_000
            return xs

        data_feed.BinanceDataFeed.fetch_history_sdk = fake_fetch
        try:
            with tempfile.TemporaryDirectory() as d:
                out = Path(d)
                wl = out / "wl.csv"
                wl.write_text("Symbol\nBTC/USDT\n", encoding="utf-8")
                cfg = out / "cfg.json"
                cfg.write_text(
                    json.dumps(
                        {
                            "data": {"days": 10, "interval": "1h"},
                            "cost": {"turnover_cost_bps": 0.0},
                            "grid": {"fast_windows": [3], "slow_windows": [6], "min_spread_bps_for_entry": [0.0]},
                            "constraints": {"min_trades": 1},
                            "report": {"topk_params": 3, "topk_per_symbol": 2},
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                rep = build_report(str(out), str(cfg), whitelist_csv=str(wl))
                self.assertTrue(bool(rep.get("per_symbol")))
                self.assertTrue(bool(rep.get("global_top")))
                assump = rep.get("assumptions", {}) if isinstance(rep.get("assumptions", {}), dict) else {}
                self.assertIn("turnover_cost_bps_effective", assump)
        finally:
            data_feed.BinanceDataFeed.fetch_history_sdk = old

    def test_score_can_change_ranking(self):
        from src.core.models import MarketData
        from src.core import data_feed
        from tools.strategy_screening_report import build_report

        old = data_feed.BinanceDataFeed.fetch_history_sdk

        def fake_fetch(self, symbol: str, days: int = 90, interval: str = "1h"):
            xs = []
            ts = 1000
            px = 100.0
            for i in range(600):
                px *= 0.995 if i % 30 < 10 else 1.002
                xs.append(MarketData(timestamp=ts, symbol=symbol, spot_price=px, perp_price=px, perp_high=px, perp_low=px, perp_close=px, funding_rate=0.0))
                ts += 3600_000
            return xs

        data_feed.BinanceDataFeed.fetch_history_sdk = fake_fetch
        try:
            with tempfile.TemporaryDirectory() as d:
                out = Path(d)
                wl = out / "wl.csv"
                wl.write_text("Symbol\nBTC/USDT\nETH/USDT\n", encoding="utf-8")
                cfg = out / "cfg.json"
                cfg.write_text(
                    json.dumps(
                        {
                            "data": {"days": 10, "interval": "1h"},
                            "cost": {"turnover_cost_bps": 0.0},
                            "grid": {"fast_windows": [2, 3], "slow_windows": [6], "min_spread_bps_for_entry": [0.0]},
                            "constraints": {"min_trades": 1, "min_symbols_global": 1},
                            "score": {"mode": "project_v1", "weights": {"ann_log_return": 1.0, "max_drawdown": 0.0}},
                            "report": {"topk_params": 5, "topk_per_symbol": 5},
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                rep = build_report(str(out), str(cfg), whitelist_csv=str(wl))
                top = (rep.get("global_top") or [])[0]
                self.assertIn("score", top)
        finally:
            data_feed.BinanceDataFeed.fetch_history_sdk = old

    def test_constraints_can_filter_candidates(self):
        from src.core.models import MarketData
        from src.core import data_feed
        from tools.strategy_screening_report import build_report

        old = data_feed.BinanceDataFeed.fetch_history_sdk

        def fake_fetch(self, symbol: str, days: int = 90, interval: str = "1h"):
            xs = []
            ts = 1000
            px = 100.0
            for i in range(300):
                px *= 0.999
                xs.append(MarketData(timestamp=ts, symbol=symbol, spot_price=px, perp_price=px, perp_high=px, perp_low=px, perp_close=px, funding_rate=0.0))
                ts += 3600_000
            return xs

        data_feed.BinanceDataFeed.fetch_history_sdk = fake_fetch
        try:
            with tempfile.TemporaryDirectory() as d:
                out = Path(d)
                wl = out / "wl.csv"
                wl.write_text("Symbol\nBTC/USDT\n", encoding="utf-8")
                cfg = out / "cfg.json"
                cfg.write_text(
                    json.dumps(
                        {
                            "data": {"days": 10, "interval": "1h"},
                            "cost": {"turnover_cost_bps": 0.0},
                            "grid": {"fast_windows": [3], "slow_windows": [6], "min_spread_bps_for_entry": [0.0]},
                            "constraints": {"min_trades": 1, "min_ann_log_return": 0.5},
                            "score": {"mode": "project_v1", "weights": {"ann_log_return": 1.0}},
                            "report": {"topk_params": 3, "topk_per_symbol": 2},
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                rep = build_report(str(out), str(cfg), whitelist_csv=str(wl))
                ps = rep.get("per_symbol") or []
                self.assertTrue(bool(ps))
                self.assertFalse(bool((ps[0] or {}).get("ok", True)))
        finally:
            data_feed.BinanceDataFeed.fetch_history_sdk = old

    def test_turnover_cost_can_use_cost_deviation_report(self):
        from src.core.models import MarketData
        from src.core import data_feed
        from tools.strategy_screening_report import build_report

        old = data_feed.BinanceDataFeed.fetch_history_sdk

        def fake_fetch(self, symbol: str, days: int = 90, interval: str = "1h"):
            xs = []
            ts = 1000
            px = 100.0
            for i in range(300):
                px *= 0.999
                xs.append(MarketData(timestamp=ts, symbol=symbol, spot_price=px, perp_price=px, perp_high=px, perp_low=px, perp_close=px, funding_rate=0.0))
                ts += 3600_000
            return xs

        data_feed.BinanceDataFeed.fetch_history_sdk = fake_fetch
        try:
            with tempfile.TemporaryDirectory() as d:
                out = Path(d)
                (out / "cost_deviation_report.json").write_text(
                    json.dumps({"observed": {"fee_bps": 6.0, "adverse_slippage_bps_mean": 3.0}}, ensure_ascii=False),
                    encoding="utf-8",
                )
                wl = out / "wl.csv"
                wl.write_text("Symbol\nBTC/USDT\n", encoding="utf-8")
                cfg = out / "cfg.json"
                cfg.write_text(
                    json.dumps(
                        {
                            "data": {"days": 10, "interval": "1h"},
                            "cost": {"turnover_cost_bps": 1.0, "use_cost_deviation_report": True},
                            "grid": {"fast_windows": [3], "slow_windows": [6], "min_spread_bps_for_entry": [0.0]},
                            "constraints": {"min_trades": 1},
                            "report": {"topk_params": 3, "topk_per_symbol": 2},
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                rep = build_report(str(out), str(cfg), whitelist_csv=str(wl))
                eff = float(((rep.get("assumptions") or {}).get("turnover_cost_bps_effective", 0.0)) or 0.0)
                self.assertAlmostEqual(eff, 9.0, places=6)
        finally:
            data_feed.BinanceDataFeed.fetch_history_sdk = old

    def test_turnover_cost_can_use_cost_deviation_events(self):
        from src.core.models import MarketData
        from src.core import data_feed
        from tools.strategy_screening_report import build_report

        old = data_feed.BinanceDataFeed.fetch_history_sdk

        def fake_fetch(self, symbol: str, days: int = 90, interval: str = "1h"):
            xs = []
            ts = 1000
            px = 100.0
            for i in range(300):
                px *= 0.999
                xs.append(MarketData(timestamp=ts, symbol=symbol, spot_price=px, perp_price=px, perp_high=px, perp_low=px, perp_close=px, funding_rate=0.0))
                ts += 3600_000
            return xs

        data_feed.BinanceDataFeed.fetch_history_sdk = fake_fetch
        try:
            with tempfile.TemporaryDirectory() as d:
                out = Path(d)
                jl = out / "cost_deviation_events.jsonl"
                jl.write_text(
                    "\n".join(
                        [
                            json.dumps({"observed": {"fee_bps": 4.0, "adverse_slippage_bps_mean": 1.0}}, ensure_ascii=False),
                            json.dumps({"observed": {"fee_bps": 6.0, "adverse_slippage_bps_mean": 3.0}}, ensure_ascii=False),
                            json.dumps({"observed": {"fee_bps": 8.0, "adverse_slippage_bps_mean": 5.0}}, ensure_ascii=False),
                        ]
                    )
                    + "\n",
                    encoding="utf-8",
                )
                wl = out / "wl.csv"
                wl.write_text("Symbol\nBTC/USDT\n", encoding="utf-8")
                cfg = out / "cfg.json"
                cfg.write_text(
                    json.dumps(
                        {
                            "data": {"days": 10, "interval": "1h"},
                            "cost": {"turnover_cost_bps": 1.0, "use_cost_deviation_events": True, "cost_deviation_lookback": 2, "use_cost_deviation_report": False},
                            "grid": {"fast_windows": [3], "slow_windows": [6], "min_spread_bps_for_entry": [0.0]},
                            "constraints": {"min_trades": 1},
                            "report": {"topk_params": 3, "topk_per_symbol": 2},
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                rep = build_report(str(out), str(cfg), whitelist_csv=str(wl))
                eff = float(((rep.get("assumptions") or {}).get("turnover_cost_bps_effective", 0.0)) or 0.0)
                self.assertAlmostEqual(eff, 11.0, places=6)
        finally:
            data_feed.BinanceDataFeed.fetch_history_sdk = old
