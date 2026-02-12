import os
import sys
import tempfile
import unittest
from pathlib import Path


class TestExecutePlanDecisionBundleGate(unittest.TestCase):
    def test_live_intent_blocked_when_decision_bundle_missing(self):
        import tools.execute_plan as tool

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            plan = out / "execution_plan_20260101.csv"
            plan.write_text("Symbol,Capital,Leverage\nBTCUSDT,100,1\n", encoding="utf-8")

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                os.environ["OUTPUT_DIR"] = str(out)
                os.environ["EXECUTOR_MODE"] = "LIVE_TESTNET"
                os.environ["BINANCE_TESTNET"] = "1"
                os.environ["CONFIRM_EXECUTE_PLAN"] = "1"
                sys.argv = ["execute_plan.py", "--output-dir", str(out), "--plan", str(plan)]
                with self.assertRaises(SystemExit) as ctx:
                    tool.main()
                self.assertIn("DECISION_BUNDLE BLOCK", str(ctx.exception))
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)


if __name__ == "__main__":
    unittest.main()
