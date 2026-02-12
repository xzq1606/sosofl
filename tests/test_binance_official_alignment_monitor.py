import sys
import unittest
from pathlib import Path


class TestBinanceOfficialAlignmentMonitor(unittest.TestCase):
    def test_compute_changes_detects_new_and_modified(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.binance_official_alignment_monitor as m

        acked = {"a": "1", "b": "2"}
        now = {"a": "1", "b": "3", "c": "4"}
        self.assertEqual(m._compute_changes(acked, now), ["b", "c"])

    def test_compute_changes_empty_when_same(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.binance_official_alignment_monitor as m

        acked = {"a": "1"}
        now = {"a": "1"}
        self.assertEqual(m._compute_changes(acked, now), [])

    def test_should_auto_resume_only_when_marker_set(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.binance_official_alignment_monitor as m

        self.assertFalse(m._should_auto_resume_on_ack({}, canary_ok=True))
        self.assertFalse(m._should_auto_resume_on_ack({"paused_by_official_alignment": True}, canary_ok=True))
        self.assertTrue(m._should_auto_resume_on_ack({"paused_by_official_alignment": True, "paused_by_official_alignment_ts_ms": 1}, canary_ok=True))
        self.assertFalse(m._should_auto_resume_on_ack({"paused_by_official_alignment": True, "paused_by_official_alignment_ts_ms": 1}, canary_ok=False))

    def test_main_parses_args(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.binance_official_alignment_monitor as m
        import tempfile
        import os

        with tempfile.TemporaryDirectory() as d:
            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                os.environ["OUTPUT_DIR"] = d
                sys.argv = ["m.py", "--output-dir", d, "--skip-canary"]
                rc = m.main()
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
