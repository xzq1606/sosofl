import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


class TestDailyStatusOutputDir(unittest.TestCase):
    def test_daily_status_writes_into_output_dir(self):
        from tools import daily_status

        with TemporaryDirectory() as td:
            root = Path(td)
            out = root / "custom_reports"
            os.environ["OUTPUT_DIR"] = str(out).replace("\\", "/")
            cur = os.getcwd()
            try:
                os.chdir(root)
                daily_status.main()
            finally:
                os.chdir(cur)
            self.assertTrue((out / "daily_status.json").exists())
            self.assertTrue((out / "daily_status_simple.md").exists())
            self.assertTrue((out / "ops_stats_report.json").exists())


if __name__ == "__main__":
    unittest.main()
