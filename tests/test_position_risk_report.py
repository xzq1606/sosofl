import json
import tempfile
import unittest
from pathlib import Path


class TestPositionRiskReport(unittest.TestCase):
    def test_observe_warn_on_critical_distance(self):
        import os

        import tools.position_risk_report as r

        fixture = [
            {"symbol": "BTCUSDT", "positionAmt": "1", "markPrice": "100", "liquidationPrice": "99", "notional": "100"},
        ]
        old = dict(os.environ)
        try:
            os.environ["POSITION_RISK_FIXTURE_JSON"] = json.dumps(fixture, ensure_ascii=False)
            with tempfile.TemporaryDirectory() as d:
                out = Path(d)
                cfg = out / "cfg.json"
                cfg.write_text(json.dumps({"version": 1, "mode": "observe", "thresholds": {"min_liquidation_distance_bps_critical": 150.0}}, ensure_ascii=False), encoding="utf-8")
                rep = r.build_report(str(out), str(cfg))
                self.assertEqual(str(rep.get("status")), "WARN")
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_enforce_fail_on_critical_distance(self):
        import os

        import tools.position_risk_report as r

        fixture = [
            {"symbol": "BTCUSDT", "positionAmt": "1", "markPrice": "100", "liquidationPrice": "99", "notional": "100"},
        ]
        old = dict(os.environ)
        try:
            os.environ["POSITION_RISK_FIXTURE_JSON"] = json.dumps(fixture, ensure_ascii=False)
            with tempfile.TemporaryDirectory() as d:
                out = Path(d)
                cfg = out / "cfg.json"
                cfg.write_text(json.dumps({"version": 1, "mode": "enforce", "thresholds": {"min_liquidation_distance_bps_critical": 150.0}}, ensure_ascii=False), encoding="utf-8")
                rep = r.build_report(str(out), str(cfg))
                self.assertEqual(str(rep.get("status")), "FAIL")
        finally:
            os.environ.clear()
            os.environ.update(old)

