import contextlib
import io
import sys
import unittest


class TestQuantctlPhaseeAutopilot(unittest.TestCase):
    def test_autopilot_dry_run_prints_two_commands(self):
        import tools.quantctl as tool

        buf = io.StringIO()
        argv0 = sys.argv[:]
        try:
            sys.argv = ["quantctl.py", "phasee", "autopilot", "--dry-run"]
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = int(tool.main())
            self.assertEqual(rc, 0)
        finally:
            sys.argv = argv0

        out = buf.getvalue().replace("\\", "/")
        self.assertIn("-m tools.phase_e_pipeline_controller", out)
        self.assertIn("tools/oneclick_execute.py", out)


if __name__ == "__main__":
    unittest.main()

