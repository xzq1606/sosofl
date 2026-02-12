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


class TestM21OfficialAlignmentGate(unittest.TestCase):
    def test_pass_when_no_changes_and_fresh(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.m21_official_alignment_gate as m21

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write_json(out / "official_alignment_report.json", {"ts_ms": int(1e13), "changed_keys_vs_acked": [], "canary_ok": True})

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                sys.argv = ["m21.py", "--output-dir", str(out), "--max-age-sec", "9999999999"]
                buf = StringIO()
                with redirect_stdout(buf):
                    rc = m21.main()
                payload = json.loads(buf.getvalue())
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 0)
            self.assertTrue(payload.get("ok"))

    def test_fail_when_changed_keys(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.m21_official_alignment_gate as m21

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write_json(out / "official_alignment_report.json", {"ts_ms": int(1e13), "changed_keys_vs_acked": ["derivatives_change_log"], "canary_ok": True})

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                sys.argv = ["m21.py", "--output-dir", str(out), "--max-age-sec", "9999999999"]
                buf = StringIO()
                with redirect_stdout(buf):
                    rc = m21.main()
                payload = json.loads(buf.getvalue())
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 2)
            self.assertFalse(payload.get("ok"))
            self.assertTrue(payload.get("reasons"))


if __name__ == "__main__":
    unittest.main()

