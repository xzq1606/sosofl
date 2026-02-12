import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _utc_ms(d: datetime) -> int:
    return int(d.replace(tzinfo=timezone.utc).timestamp() * 1000)


class TestPhaseEWeeklySummary(unittest.TestCase):
    def test_weekly_summary_smoke(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            daily = out / "daily_reports"
            end_date = "20260125"
            end_dt = datetime.strptime(end_date, "%Y%m%d")
            for i in range(7):
                ds = (end_dt - timedelta(days=i)).strftime("%Y%m%d")
                _write_json(
                    daily / f"daily_summary_{ds}.json",
                    {"date": ds, "apply_plan_ok": True, "gate_ok": True, "beta_scan_ok": True, "m5_exec_quality_report_ok": True, "exec_quality_ok": True},
                )
                _write_json(out / f"exec_quality_daily_{ds}.json", {"metrics": {"orders": 10, "order_error_count": 0, "avg_slippage_bps": 2.0}})

            day0 = datetime.strptime(end_date, "%Y%m%d")
            start = day0.replace(hour=0, minute=0, second=0, microsecond=0)
            _append_jsonl(out / "alerts.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=1)), "kind": "phase_e_daily_gate", "status": "FAIL", "note": "NO-GO"})
            _append_jsonl(out / "risk_events.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=2)), "new_mode": "ONLY_REDUCE", "reason": "x"})
            _append_jsonl(out / "risk_events.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=3)), "new_mode": "HALT", "reason": "y"})
            _write_json(out / "m16_phase_e_upgrade_report.json", {"ok": False, "reasons": ["missing_daily_summary=20260120"]})

            env = dict(os.environ)
            env["OUTPUT_DIR"] = str(out)
            p = subprocess.run(
                [os.environ.get("PYTHON", "python"), "-m", "tools.phase_e_weekly_summary", "--output-dir", str(out), "--end-date", end_date, "--days", "7"],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertEqual(p.returncode, 0, msg=p.stdout)
            week = "2026-W04"
            out_path = out / "weekly_reports" / f"weekly_summary_{week}.json"
            self.assertTrue(out_path.exists())
            obj = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(obj.get("week"), week)
            self.assertFalse(obj.get("upgrade_ready"))
            self.assertTrue(int(obj.get("critical_alerts", 0) or 0) >= 1)
            self.assertTrue(int(obj.get("halt_count", 0) or 0) >= 1)


if __name__ == "__main__":
    unittest.main()

