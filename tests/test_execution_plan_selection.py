import os
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


class TestExecutionPlanSelection(unittest.TestCase):
    def test_find_execution_plan_does_not_fallback_to_reports(self):
        import run_executor

        with TemporaryDirectory() as td:
            root = Path(td)
            out_root = root / "out"
            out_root.mkdir(parents=True, exist_ok=True)

            plan_out = out_root / "execution_plan_out.csv"
            plan_out.write_text("Symbol,Weight\nBTCUSDT,1\n", encoding="utf-8")

            reports = root / "reports"
            reports.mkdir(parents=True, exist_ok=True)
            plan_reports = reports / "execution_plan_reports.csv"
            plan_reports.write_text("Symbol,Weight\nETHUSDT,1\n", encoding="utf-8")
            time.sleep(0.01)
            plan_reports.write_text("Symbol,Weight\nETHUSDT,1\n", encoding="utf-8")

            cur = os.getcwd()
            try:
                os.chdir(root)
                picked = run_executor._find_execution_plan_path(str(out_root))
            finally:
                os.chdir(cur)

            self.assertIsNotNone(picked)
            self.assertTrue(str(picked).replace("\\", "/").endswith("execution_plan_out.csv"))


if __name__ == "__main__":
    unittest.main()

