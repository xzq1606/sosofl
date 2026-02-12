import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path


class TestOneclickSnapshotDiff(unittest.TestCase):
    def _write_json(self, path: Path, obj: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def test_snapshot_diff_reports_internal_delta(self):
        from tools.oneclick_snapshot_diff import main as diff_main

        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            snap = out / "snapshots"
            a = snap / "1000_a"
            b = snap / "2000_b"
            a.mkdir(parents=True, exist_ok=True)
            b.mkdir(parents=True, exist_ok=True)

            self._write_json(a / "meta.json", {"ts_ms": 1000})
            self._write_json(b / "meta.json", {"ts_ms": 2000})
            self._write_json(a / "oneclick_status.json", {"pause_entries": True})
            self._write_json(b / "oneclick_status.json", {"pause_entries": False})
            self._write_json(a / "capital_readiness_report.json", {"decision": "BLOCK", "unlock_in_min": 60})
            self._write_json(b / "capital_readiness_report.json", {"decision": "GO", "unlock_in_min": 0})
            self._write_json(
                a / "oneclick_bundle.json",
                {"internal_only_reduce_24h": {"total": 2, "counts": {"execute_plan_missing_stop": 2}, "latest_ts": {"execute_plan_missing_stop": 111}}},
            )
            self._write_json(
                b / "oneclick_bundle.json",
                {"internal_only_reduce_24h": {"total": 3, "counts": {"execute_plan_missing_stop": 3}, "latest_ts": {"execute_plan_missing_stop": 222}}},
            )

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
                rc = int(diff_main(["--output-dir", str(out)]))
            self.assertEqual(rc, 0)

            lines = [ln for ln in buf.getvalue().splitlines() if ln.strip()]
            self.assertTrue(lines[0].startswith("SNAPDIFF "))
            self.assertTrue(any(ln.startswith("INTERNAL24H ") for ln in lines))
            self.assertTrue(any("delta_total=1" in ln for ln in lines))


if __name__ == "__main__":
    unittest.main()
