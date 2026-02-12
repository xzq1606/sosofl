import json
import tempfile
import unittest
from pathlib import Path


class TestRiskBudgetReport(unittest.TestCase):
    def test_observe_warn_when_missing_snapshot(self):
        import tools.risk_budget_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "observe"}, ensure_ascii=False), encoding="utf-8")
            rep = r.build_report(str(out), str(cfg))
            self.assertEqual(str(rep.get("status")), "WARN")

    def test_enforce_fail_on_over_utilization(self):
        import tools.risk_budget_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "live_pnl_snapshot.jsonl").write_text(
                json.dumps({"ts_ms": 1, "account": {"total_notional": 200.0, "positions_count": 1, "total_unrealized_pnl": 0.0}, "income_24h": {"funding": 0.0}}) + "\n",
                encoding="utf-8",
            )
            (out / "position_risk_report.json").write_text(json.dumps({"metrics": {"min_liquidation_distance_bps": 10000.0}}, ensure_ascii=False), encoding="utf-8")
            cfg = out / "cfg.json"
            cfg.write_text(
                json.dumps({"version": 1, "mode": "enforce", "limits": {"max_total_notional_utilization": 0.95}}, ensure_ascii=False),
                encoding="utf-8",
            )
            import os

            old = dict(os.environ)
            try:
                os.environ["MAX_TOTAL_NOTIONAL"] = "100"
                rep = r.build_report(str(out), str(cfg))
                self.assertEqual(str(rep.get("status")), "FAIL")
            finally:
                os.environ.clear()
                os.environ.update(old)

    def test_enforce_fail_on_liquidation_distance(self):
        import tools.risk_budget_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "live_pnl_snapshot.jsonl").write_text(
                json.dumps({"ts_ms": 1, "account": {"total_notional": 50.0, "positions_count": 1, "total_unrealized_pnl": 0.0}, "income_24h": {"funding": 0.0}}) + "\n",
                encoding="utf-8",
            )
            (out / "position_risk_report.json").write_text(json.dumps({"metrics": {"min_liquidation_distance_bps": 50.0}}, ensure_ascii=False), encoding="utf-8")
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "enforce", "limits": {"min_liquidation_distance_bps_critical": 100.0}}, ensure_ascii=False), encoding="utf-8")
            rep = r.build_report(str(out), str(cfg))
            self.assertEqual(str(rep.get("status")), "FAIL")

    def test_enforce_fail_on_concentration_budget(self):
        import tools.risk_budget_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "live_pnl_snapshot.jsonl").write_text(
                json.dumps({"ts_ms": 1, "account": {"total_notional": 50.0, "positions_count": 1, "total_unrealized_pnl": 0.0}, "income_24h": {"funding": 0.0}}) + "\n",
                encoding="utf-8",
            )
            (out / "position_risk_report.json").write_text(json.dumps({"metrics": {"min_liquidation_distance_bps": 10000.0}}, ensure_ascii=False), encoding="utf-8")
            (out / "concentration_budget_report.json").write_text(json.dumps({"status": "FAIL"}, ensure_ascii=False), encoding="utf-8")
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "enforce"}, ensure_ascii=False), encoding="utf-8")
            rep = r.build_report(str(out), str(cfg))
            self.assertEqual(str(rep.get("status")), "FAIL")

    def test_enforce_fail_on_concentration_sizing(self):
        import tools.risk_budget_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "live_pnl_snapshot.jsonl").write_text(
                json.dumps({"ts_ms": 1, "account": {"total_notional": 50.0, "positions_count": 1, "total_unrealized_pnl": 0.0}, "income_24h": {"funding": 0.0}}) + "\n",
                encoding="utf-8",
            )
            (out / "position_risk_report.json").write_text(json.dumps({"metrics": {"min_liquidation_distance_bps": 10000.0}}, ensure_ascii=False), encoding="utf-8")
            (out / "concentration_budget_report.json").write_text(json.dumps({"status": "PASS"}, ensure_ascii=False), encoding="utf-8")
            (out / "concentration_sizing_report.json").write_text(json.dumps({"status": "FAIL"}, ensure_ascii=False), encoding="utf-8")
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "enforce"}, ensure_ascii=False), encoding="utf-8")
            rep = r.build_report(str(out), str(cfg))
            self.assertEqual(str(rep.get("status")), "FAIL")

    def test_enforce_pass_when_fixed_by_sizing_budget_after(self):
        import tools.risk_budget_report as r

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "live_pnl_snapshot.jsonl").write_text(
                json.dumps({"ts_ms": 1, "account": {"total_notional": 50.0, "positions_count": 1, "total_unrealized_pnl": 0.0}, "income_24h": {"funding": 0.0}}) + "\n",
                encoding="utf-8",
            )
            (out / "position_risk_report.json").write_text(json.dumps({"metrics": {"min_liquidation_distance_bps": 10000.0}}, ensure_ascii=False), encoding="utf-8")
            (out / "concentration_budget_report.json").write_text(json.dumps({"status": "FAIL"}, ensure_ascii=False), encoding="utf-8")
            (out / "concentration_budget_after_sizing_report.json").write_text(json.dumps({"status": "PASS"}, ensure_ascii=False), encoding="utf-8")
            cfg = out / "cfg.json"
            cfg.write_text(json.dumps({"version": 1, "mode": "enforce"}, ensure_ascii=False), encoding="utf-8")
            rep = r.build_report(str(out), str(cfg))
            self.assertNotEqual(str(rep.get("status")), "FAIL")
