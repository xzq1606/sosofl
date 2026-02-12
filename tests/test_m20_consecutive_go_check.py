import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class TestM20ConsecutiveGoCheck(unittest.TestCase):
    def test_pass_when_enough_consecutive_go(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.m20_consecutive_go_check as m20

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            runs = out / "acceptance_runs"
            _write_json(runs / "20260101_000001_a" / "production_gate_report.json", {"ok": False, "profile": "p"})
            _write_json(runs / "20260101_000002_b" / "production_gate_report.json", {"ok": True, "profile": "p"})
            _write_json(runs / "20260101_000003_c" / "production_gate_report.json", {"ok": True, "profile": "p"})
            _write_json(runs / "20260101_000004_d" / "production_gate_report.json", {"ok": True, "profile": "p"})

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                sys.argv = ["m20_consecutive_go_check.py", "--output-dir", str(out), "--profile", "p", "--min-go", "3", "--lookback", "10"]
                buf = StringIO()
                with redirect_stdout(buf):
                    rc = m20.main()
                payload = json.loads(buf.getvalue())
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 0)
            self.assertTrue(payload.get("ok"))
            self.assertEqual(payload.get("consecutive_go"), 3)

    def test_fail_when_first_is_not_ok(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.m20_consecutive_go_check as m20

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            runs = out / "acceptance_runs"
            _write_json(runs / "20260101_000001_a" / "production_gate_report.json", {"ok": True, "profile": "p"})
            _write_json(runs / "20260101_000002_b" / "production_gate_report.json", {"ok": False, "profile": "p"})

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                sys.argv = ["m20_consecutive_go_check.py", "--output-dir", str(out), "--profile", "p", "--min-go", "1", "--lookback", "10"]
                buf = StringIO()
                with redirect_stdout(buf):
                    rc = m20.main()
                payload = json.loads(buf.getvalue())
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 2)
            self.assertFalse(payload.get("ok"))
            self.assertEqual(payload.get("consecutive_go"), 0)


if __name__ == "__main__":
    unittest.main()
