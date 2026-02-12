import json
import tempfile
import time
import unittest
from pathlib import Path


class TestPhaseEAutoRollback(unittest.TestCase):
    def test_recent_risk_stats_ignores_forced_only_reduce(self):
        import tools.phase_e_auto_rollback as ar

        now_ms = int(time.time() * 1000)
        rows = [
            {"ts_ms": now_ms - 1000, "new_mode": "ONLY_REDUCE", "reason": "connectivity_failed:FORCED"},
            {"ts_ms": now_ms - 900, "new_mode": "ONLY_REDUCE", "reason": "ops_pause"},
            {"ts_ms": now_ms - 800, "new_mode": "HALT", "reason": "time_skew"},
        ]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "risk_events.jsonl"
            p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
            st = ar._recent_risk_stats(p, lookback_minutes=60.0, only_reduce_day_cap=4)
            self.assertEqual(int(st.get("day_only_reduce", 0)), 0)
            self.assertEqual(int(st.get("recent_only_reduce", 0)), 0)
            self.assertEqual(int(st.get("recent_halt", 0)), 1)

    def test_main_uses_decision_bundle_profitability(self):
        import os
        import sys

        import tools.phase_e_auto_rollback as ar

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "decision_bundle.json").write_text(
                json.dumps({"signals": {"profitability": {"ok": False, "category": "REGRESSION"}}}, ensure_ascii=False),
                encoding="utf-8",
            )
            env_path = out / "env.phase_e"
            env_path.write_text("CONFIRM_EXECUTE_PLAN=1\nAPPLY_EXECUTION_PLAN=1\n", encoding="utf-8")
            os.environ["OUTPUT_DIR"] = str(out)
            os.environ["PHASEE_AUTO_ROLLBACK_ENABLED"] = "1"
            os.environ["PHASEE_AUTO_ROLLBACK_REQUIRE_M14_OK"] = "1"
            os.environ["PHASEE_AUTO_ROLLBACK_MAX_TOTAL_NOTIONAL"] = "100"

            old_argv = sys.argv[:]
            try:
                sys.argv = ["phase_e_auto_rollback.py", "--env-path", str(env_path), "--dry-run"]
                rc = ar.main()
                self.assertEqual(int(rc), 2)
            finally:
                sys.argv = old_argv
                for k in ["OUTPUT_DIR", "PHASEE_AUTO_ROLLBACK_ENABLED", "PHASEE_AUTO_ROLLBACK_REQUIRE_M14_OK", "PHASEE_AUTO_ROLLBACK_MAX_TOTAL_NOTIONAL"]:
                    os.environ.pop(k, None)

            alerts = (out / "alerts.jsonl").read_text(encoding="utf-8").splitlines()
            last = json.loads(alerts[-1])
            self.assertTrue(any("profitability_fail:REGRESSION" in str(x) for x in last.get("reasons", [])))
            self.assertTrue(isinstance(last.get("decision_bundle"), dict))
