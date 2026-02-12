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


class TestM19UnattendedOpsCheck(unittest.TestCase):
    def test_pass_when_states_fresh(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.m19_unattended_ops_check as m19

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now = m19._now_ms()
            _write_json(out / "auto_remediate_state.json", {"ts_ms": now})
            _write_json(out / "telegram_notifier_state.json", {"ts_ms": now})

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                sys.argv = ["m19_unattended_ops_check.py", "--output-dir", str(out), "--max-age-sec", "60"]
                buf = StringIO()
                with redirect_stdout(buf):
                    rc = m19.main()
                payload = json.loads(buf.getvalue())
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 0)
            self.assertTrue(payload.get("ok"))

    def test_fail_when_missing(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.m19_unattended_ops_check as m19

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                sys.argv = ["m19_unattended_ops_check.py", "--output-dir", str(out), "--max-age-sec", "60"]
                buf = StringIO()
                with redirect_stdout(buf):
                    rc = m19.main()
                payload = json.loads(buf.getvalue())
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 2)
            self.assertFalse(payload.get("ok"))
            self.assertIn("auto_remediate_state_stale_or_missing", payload.get("blockers") or [])
            self.assertIn("telegram_notifier_state_stale_or_missing", payload.get("blockers") or [])


if __name__ == "__main__":
    unittest.main()

