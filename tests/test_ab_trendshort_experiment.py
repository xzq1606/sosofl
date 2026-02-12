import tempfile
import unittest
from pathlib import Path


class TestAbTrendshortExperiment(unittest.TestCase):
    def test_deep_merge(self):
        from tools.ab_trendshort_experiment import _deep_merge

        base = {"a": 1, "b": {"x": 1, "y": 2}}
        ov = {"b": {"y": 3}, "c": 9}
        out = _deep_merge(base, ov)
        self.assertEqual(out["a"], 1)
        self.assertEqual(out["b"]["x"], 1)
        self.assertEqual(out["b"]["y"], 3)
        self.assertEqual(out["c"], 9)

    def test_compare_reports_shape(self):
        from tools.ab_trendshort_experiment import compare_reports

        a = {"run_id": "a", "aggregate": {"mean_return_pct": 1.0, "symbols_ok": 1}, "summaries": [{"ok": True, "symbol": "BTC/USDT", "metrics": {"Net ReturnPct": 1.0}}]}
        b = {"run_id": "b", "aggregate": {"mean_return_pct": 2.0, "symbols_ok": 1}, "summaries": [{"ok": True, "symbol": "BTC/USDT", "metrics": {"Net ReturnPct": 2.0}}]}
        rep = compare_reports(a, b)
        self.assertEqual(rep["kind"], "AB_COMPARE_TREND_SHORT")
        self.assertTrue(isinstance(rep.get("per_symbol"), list))

