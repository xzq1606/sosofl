import json
import os
import tempfile
import unittest


def _write_healthcheck(out_dir: str, health: dict) -> None:
    os.makedirs(out_dir, exist_ok=True)
    p = os.path.join(out_dir, "healthcheck.json")
    with open(p, "w", encoding="utf-8") as f:
        f.write(json.dumps(health, ensure_ascii=False, indent=2) + "\n")


class TestM10HealthcheckCheck(unittest.TestCase):
    def test_pass_numeric_skew_under_limit(self):
        from tools import m10_healthcheck_check

        with tempfile.TemporaryDirectory() as td:
            _write_healthcheck(
                td,
                {
                    "policy_hash": "x",
                    "pause_entries": False,
                    "mode": "LIVE",
                    "time": {"exchange_skew_ms": 100},
                    "connectivity": {"ok": True, "results": []},
                },
            )
            old_argv = list(os.sys.argv)
            try:
                os.sys.argv = [
                    "tools.m10_healthcheck_check",
                    "--output-dir",
                    td,
                    "--require-connectivity",
                    "--require-time-skew-field",
                    "--require-time-skew-numeric",
                    "--max-abs-skew-ms",
                    "1500",
                ]
                m10_healthcheck_check.main()
            finally:
                os.sys.argv = old_argv

    def test_fail_null_skew_when_numeric_required(self):
        from tools import m10_healthcheck_check

        with tempfile.TemporaryDirectory() as td:
            _write_healthcheck(
                td,
                {
                    "policy_hash": "x",
                    "pause_entries": False,
                    "mode": "LIVE",
                    "time": {"exchange_skew_ms": None},
                    "connectivity": {"ok": True, "results": []},
                },
            )
            old_argv = list(os.sys.argv)
            try:
                os.sys.argv = [
                    "tools.m10_healthcheck_check",
                    "--output-dir",
                    td,
                    "--require-time-skew-field",
                    "--require-time-skew-numeric",
                ]
                with self.assertRaises(SystemExit):
                    m10_healthcheck_check.main()
            finally:
                os.sys.argv = old_argv

    def test_fail_skew_over_limit(self):
        from tools import m10_healthcheck_check

        with tempfile.TemporaryDirectory() as td:
            _write_healthcheck(
                td,
                {
                    "policy_hash": "x",
                    "pause_entries": False,
                    "mode": "LIVE",
                    "time": {"exchange_skew_ms": 2500},
                    "connectivity": {"ok": True, "results": []},
                },
            )
            old_argv = list(os.sys.argv)
            try:
                os.sys.argv = [
                    "tools.m10_healthcheck_check",
                    "--output-dir",
                    td,
                    "--require-time-skew-field",
                    "--require-time-skew-numeric",
                    "--max-abs-skew-ms",
                    "1500",
                ]
                with self.assertRaises(SystemExit):
                    m10_healthcheck_check.main()
            finally:
                os.sys.argv = old_argv


if __name__ == "__main__":
    unittest.main()

