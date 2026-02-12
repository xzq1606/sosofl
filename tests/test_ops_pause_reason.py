import json
import os
import sys
import tempfile
import unittest
from pathlib import Path


class TestOpsPauseReason(unittest.TestCase):
    def _run_ops_pause(self, out: Path, action: str, *, reason: str | None = None, env_reason: str | None = None) -> None:
        import tools.ops_pause as op

        old_argv = list(sys.argv)
        old_env = dict(os.environ)
        try:
            os.environ["OUTPUT_DIR"] = str(out)
            if env_reason is None:
                os.environ.pop("OPS_PAUSE_REASON", None)
            else:
                os.environ["OPS_PAUSE_REASON"] = str(env_reason)
            argv = ["tools.ops_pause", action]
            if reason is not None:
                argv += ["--reason", str(reason)]
            sys.argv = argv
            op.main()
        finally:
            sys.argv = old_argv
            os.environ.clear()
            os.environ.update(old_env)

    def test_reason_cleared_and_last_reason_kept(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            p = out / "ops_state.json"

            self._run_ops_pause(out, "on", reason="r1")
            st = json.loads(p.read_text(encoding="utf-8"))
            self.assertTrue(bool(st.get("pause_entries", False)))
            self.assertEqual(str(st.get("reason", "") or ""), "r1")

            self._run_ops_pause(out, "off")
            st2 = json.loads(p.read_text(encoding="utf-8"))
            self.assertFalse(bool(st2.get("pause_entries", True)))
            self.assertTrue("reason" not in st2)
            self.assertEqual(str(st2.get("last_reason", "") or ""), "r1")

    def test_env_reason_applies_to_on(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            p = out / "ops_state.json"

            self._run_ops_pause(out, "on", env_reason="r2")
            st = json.loads(p.read_text(encoding="utf-8"))
            self.assertTrue(bool(st.get("pause_entries", False)))
            self.assertEqual(str(st.get("reason", "") or ""), "r2")

            self._run_ops_pause(out, "on", env_reason="")
            st2 = json.loads(p.read_text(encoding="utf-8"))
            self.assertTrue(bool(st2.get("pause_entries", False)))
            self.assertTrue("reason" not in st2)

