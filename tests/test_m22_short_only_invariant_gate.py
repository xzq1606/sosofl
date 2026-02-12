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


class TestM22ShortOnlyInvariantGate(unittest.TestCase):
    def test_pass_when_all_post_amt_non_positive(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.m22_short_only_invariant_gate as m22

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write_json(
                out / "oms_state.json",
                {
                    "execution_plan_apply": {
                        "ts_ms": 123,
                        "dry_run": False,
                        "achievements": [
                            {"symbol": "BTCUSDT", "post_amt": -0.1},
                            {"symbol": "ETHUSDT", "post_amt": 0.0},
                        ],
                    }
                },
            )

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                os.environ["SHORT_ONLY_ENFORCE"] = "1"
                sys.argv = ["m22.py", "--output-dir", str(out)]
                buf = StringIO()
                with redirect_stdout(buf):
                    rc = m22.main()
                payload = json.loads(buf.getvalue())
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 0)
            self.assertTrue(payload.get("ok"))

    def test_fail_when_long_detected(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.m22_short_only_invariant_gate as m22

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write_json(
                out / "oms_state.json",
                {"execution_plan_apply": {"ts_ms": 123, "dry_run": False, "achievements": [{"symbol": "BTCUSDT", "post_amt": 0.1}]}},
            )

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                os.environ["SHORT_ONLY_ENFORCE"] = "1"
                sys.argv = ["m22.py", "--output-dir", str(out)]
                buf = StringIO()
                with redirect_stdout(buf):
                    with self.assertRaises(SystemExit):
                        m22.main()
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)


if __name__ == "__main__":
    unittest.main()

