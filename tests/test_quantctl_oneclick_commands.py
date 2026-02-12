import contextlib
import io
import sys
import unittest


class TestQuantctlOneclickCommands(unittest.TestCase):
    def _run(self, argv: list[str]) -> str:
        import tools.quantctl as tool

        buf = io.StringIO()
        argv0 = sys.argv[:]
        try:
            sys.argv = ["quantctl.py", *argv]
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = int(tool.main())
            self.assertEqual(rc, 0)
        finally:
            sys.argv = argv0
        return buf.getvalue()

    def test_oneclick_day0_dry_run_prints_command(self):
        out = self._run(["oneclick", "day0", "--dry-run"])
        self.assertIn("tools/oneclick_day0.py", out.replace("\\", "/"))

    def test_oneclick_stop_dry_run_prints_command(self):
        out = self._run(["oneclick", "stop", "--dry-run"])
        self.assertIn("tools/oneclick_stop.py", out.replace("\\", "/"))

    def test_oneclick_execute_dry_run_prints_command(self):
        out = self._run(["oneclick", "execute", "--dry-run"])
        self.assertIn("tools/oneclick_execute.py", out.replace("\\", "/"))


if __name__ == "__main__":
    unittest.main()
