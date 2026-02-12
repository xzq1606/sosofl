import json
import tempfile
import unittest
from pathlib import Path


class TestResearchStatGateReport(unittest.TestCase):
    def test_dsr_proxy_computes(self):
        import tools.research_stat_gate_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            rows = []
            for i in range(200):
                rows.append({"sharpe_avg": 0.4 + (i / 200.0) * 0.2, "ann_log_return": 0.05, "turnover_per_year": 5.0, "trades_per_year": 200.0})
            rows.insert(0, {"sharpe_avg": 1.8, "ann_log_return": 0.2, "turnover_per_year": 3.0, "trades_per_year": 120.0})
            (out / "strategy_screening_report.json").write_text(
                json.dumps({"universe": {"days": 365, "interval": "1h"}, "global_top": rows}, ensure_ascii=False),
                encoding="utf-8",
            )
            rep = r.build_report(str(out), min_psr_prob=0.1, min_dsr_prob=0.1, max_pbo=0.99)
            self.assertTrue(rep.get("ok"))
            m = rep.get("metrics") or {}
            self.assertTrue(m.get("psr_prob") is not None)
            self.assertTrue(m.get("dsr_prob") is not None)
            self.assertTrue(m.get("sharpe_star") is not None)

    def test_pbo_cscv_from_trials_report(self):
        import tools.research_stat_gate_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "strategy_screening_report.json").write_text(
                json.dumps({"universe": {"days": 365, "interval": "1h"}, "global_top": [{"sharpe_avg": 1.0, "ann_log_return": 0.1}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            tdir = out / "strategy_trials"
            tdir.mkdir(parents=True, exist_ok=True)
            trials = []
            base = [0.0002] * 2600 + [-0.0001] * 400
            for i in range(6):
                rt = [x + (i * 1e-6) for x in base]
                trials.append(
                    {
                        "key": f"t{i}",
                        "params": {"fast": 10 + i, "slow": 30 + i, "min_spread_bps": 0.0},
                        "symbols_used": 10,
                        "bars": len(rt),
                        "moments": {"n": len(rt), "mean": 0.0, "std": 0.01, "skew": 0.0, "kurtosis": 3.0, "autocorr1": 0.0},
                        "sharpe": 0.5 + 0.05 * i,
                        "returns_tail": rt,
                    }
                )
            (tdir / "strategy_trials_report.json").write_text(
                json.dumps({"bars_per_year": 365.0, "trials": trials}, ensure_ascii=False),
                encoding="utf-8",
            )
            rep = r.build_report(str(out), min_psr_prob=0.0, min_dsr_prob=0.0, max_pbo=1.0, n_groups=8, k_is=4)
            m = rep.get("metrics") or {}
            self.assertTrue(m.get("pbo_detail") is not None)
            self.assertTrue(m.get("pbo") is not None)

    def test_testnet_missing_trials_warn_only(self):
        import tools.research_stat_gate_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "decision_bundle.json").write_text(json.dumps({"stage": "TESTNET"}), encoding="utf-8")
            (out / "strategy_screening_report.json").write_text(
                json.dumps({"universe": {"days": 365, "interval": "1h"}, "global_top": []}, ensure_ascii=False),
                encoding="utf-8",
            )
            rep = r.build_report(str(out))
            self.assertEqual(rep.get("status"), "WARN")
            self.assertTrue(rep.get("ok"))
            self.assertEqual(rep.get("reasons") or [], [])
