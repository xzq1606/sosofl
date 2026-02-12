import json
import os
import tempfile
import unittest
from pathlib import Path


class TestRunExecutorUnrealizedWarn(unittest.TestCase):
    def test_emits_and_recovers(self):
        from run_executor import _maybe_alert_unrealized_loss

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            os.environ["UNREALIZED_LOSS_WARN_ABS"] = "100"
            os.environ["UNREALIZED_LOSS_WARN_THROTTLE_SEC"] = "3600"
            try:
                _maybe_alert_unrealized_loss(out, 1000, "LIVE", {"total_unrealized_pnl": -120.0}, {"max_unrealized_loss_abs": 500})
                _maybe_alert_unrealized_loss(out, 2000, "LIVE", {"total_unrealized_pnl": -110.0}, {"max_unrealized_loss_abs": 500})
                _maybe_alert_unrealized_loss(out, 3000, "LIVE", {"total_unrealized_pnl": -10.0}, {"max_unrealized_loss_abs": 500})
            finally:
                os.environ.pop("UNREALIZED_LOSS_WARN_ABS", None)
                os.environ.pop("UNREALIZED_LOSS_WARN_THROTTLE_SEC", None)

            alerts = []
            p = out / "alerts.jsonl"
            for ln in p.read_text(encoding="utf-8").splitlines():
                alerts.append(json.loads(ln))
            self.assertEqual(alerts[0]["status"], "FAIL")
            self.assertEqual(alerts[-1]["status"], "PASS")
            st = json.loads((out / "unrealized_loss_warn_state.json").read_text(encoding="utf-8"))
            self.assertFalse(st.get("active", True))

