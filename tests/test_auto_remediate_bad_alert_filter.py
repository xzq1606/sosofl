import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


class TestAutoRemediateBadAlertFilter(unittest.TestCase):
    def test_gate_and_pnl_warn_not_counted_as_bad(self):
        import tools.auto_remediate as ar

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now = int(time.time() * 1000)
            _write_json(out / "healthcheck.json", {"ts_ms": now, "mode": "LIVE", "pause_entries": False, "connectivity": {}, "api": {}})
            _append_jsonl(out / "reconciliation_report.jsonl", {"ts_ms": now, "severity": "OK"})
            _append_jsonl(out / "risk_events.jsonl", {"ts_ms": now, "new_mode": "NORMAL"})
            _append_jsonl(out / "live_pnl_snapshot.jsonl", {"ts_ms": now, "account": {"total_unrealized_pnl": 0.0, "total_notional": 0.0}})

            _append_jsonl(out / "alerts.jsonl", {"ts_ms": now, "kind": "phase_e_daily_gate", "status": "FAIL"})
            _append_jsonl(out / "alerts.jsonl", {"ts_ms": now, "kind": "unrealized_loss_warn", "status": "FAIL"})
            _append_jsonl(out / "alerts.jsonl", {"ts_ms": now, "kind": "some_real_failure", "status": "FAIL"})

            env0 = dict(os.environ)
            try:
                os.environ["OUTPUT_DIR"] = str(out)
                overall, reasons, detail = ar._compute_overall(now)
            finally:
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(detail.get("bad_alerts_2h"), 1)
            self.assertIn("bad_alerts_2h=1", reasons)
            self.assertEqual(overall, "需要关注")

    def test_does_not_unpause_if_already_paused(self):
        import tools.auto_remediate as ar

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now = int(time.time() * 1000)
            _write_json(out / "healthcheck.json", {"ts_ms": now, "mode": "LIVE", "pause_entries": True, "connectivity": {}, "api": {}})
            _append_jsonl(out / "reconciliation_report.jsonl", {"ts_ms": now, "severity": "OK"})
            _append_jsonl(out / "risk_events.jsonl", {"ts_ms": now, "new_mode": "ONLY_REDUCE"})
            _append_jsonl(out / "live_pnl_snapshot.jsonl", {"ts_ms": now, "account": {"total_unrealized_pnl": 0.0, "total_notional": 0.0}})

            pauses: list[bool] = []

            env0 = dict(os.environ)
            try:
                os.environ["OUTPUT_DIR"] = str(out)
                os.environ["AUTO_REMEDIATE_MIN_INTERVAL_SEC"] = "0"
                with patch.object(ar, "_pause", side_effect=lambda on: pauses.append(bool(on))):
                    with patch.object(ar, "_run_smoke", return_value=0):
                        with self.assertRaises(SystemExit) as cm:
                            ar.main()
            finally:
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(getattr(cm.exception, "code", None), 0)
            self.assertNotIn(False, pauses)


if __name__ == "__main__":
    unittest.main()
