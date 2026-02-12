import json
import tempfile
import unittest
from pathlib import Path


class TestM14ProfitabilityCheckFunding(unittest.TestCase):
    def test_funding_sum_threshold_blocks(self):
        import os
        import sys

        import tools.m14_profitability_check as m14

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "live_pnl_daily.csv").write_text(
                "date,net_income\n2026-01-01,1\n2026-01-02,1\n2026-01-03,1\n",
                encoding="utf-8",
            )
            (out / "income_events.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"time": 1767225600000, "incomeType": "FUNDING_FEE", "income": -5.0, "symbol": "BTCUSDT"}, ensure_ascii=False),
                        json.dumps({"time": 1767312000000, "incomeType": "FUNDING_FEE", "income": -6.0, "symbol": "BTCUSDT"}, ensure_ascii=False),
                        json.dumps({"time": 1767398400000, "incomeType": "FUNDING_FEE", "income": -7.0, "symbol": "BTCUSDT"}, ensure_ascii=False),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            cfg = out / "m14.json"
            cfg.write_text(json.dumps({"window_days": 3, "min_days_covered": 3, "min_sum_funding_usdt": -10.0}, ensure_ascii=False), encoding="utf-8")

            old_output_dir = os.environ.get("OUTPUT_DIR")
            old_m14_cfg = os.environ.get("M14_CFG")
            old_argv = sys.argv[:]
            try:
                os.environ["OUTPUT_DIR"] = str(out)
                os.environ["M14_CFG"] = str(cfg)
                sys.argv = ["m14_profitability_check.py"]
                rc = m14.main()
                self.assertNotEqual(int(rc), 0)
            finally:
                sys.argv = old_argv
                if old_output_dir is None:
                    os.environ.pop("OUTPUT_DIR", None)
                else:
                    os.environ["OUTPUT_DIR"] = old_output_dir
                if old_m14_cfg is None:
                    os.environ.pop("M14_CFG", None)
                else:
                    os.environ["M14_CFG"] = old_m14_cfg

            rep = json.loads((out / "m14_profitability_report.json").read_text(encoding="utf-8"))
            self.assertFalse(rep.get("ok"))
            self.assertTrue(any(str(x).startswith("funding_sum_usdt=") for x in (rep.get("reasons") or [])))
            inc = rep.get("income") or {}
            self.assertTrue(inc.get("funding_sum_usdt") is not None)
