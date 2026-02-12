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


class TestM17AToBGate(unittest.TestCase):
    def test_m17_go_smoke(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            daily = out / "daily_reports"
            end_date = "20260125"
            end_dt = datetime.strptime(end_date, "%Y%m%d")
            for i in range(3):
                ds = (end_dt - timedelta(days=i)).strftime("%Y%m%d")
                _write_json(daily / f"daily_summary_{ds}.json", {"date": ds, "gate_ok": True})

            day0 = datetime.strptime(end_date, "%Y%m%d")
            start = day0.replace(hour=0, minute=0, second=0, microsecond=0)
            _append_jsonl(out / "risk_events.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=1)), "new_mode": "ONLY_REDUCE", "reason": "x"})
            _append_jsonl(out / "risk_events.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=2)), "new_mode": "ONLY_REDUCE", "reason": "y"})
            _append_jsonl(out / "executor_events.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=3)), "kind": "ORDER_FINAL_STATE"})

            cfg = out / "m17_cfg.json"
            _write_json(
                cfg,
                {
                    "stability": {"required_consecutive_days": 3, "field": "gate_ok", "require_calendar_consecutive": True},
                    "alerts": {"critical_alerts_cap": 0},
                    "risk_events": {"halt_transitions_cap_per_day": 0, "only_reduce_transitions_cap_per_day": 2},
                    "executor_events": {"require_non_empty": True},
                },
            )

            env = dict(os.environ)
            env["OUTPUT_DIR"] = str(out)
            p = subprocess.run(
                [os.environ.get("PYTHON", "python"), "-m", "tools.m17_a_to_b_gate", "--output-dir", str(out), "--cfg", str(cfg), "--date", end_date],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertEqual(p.returncode, 0, msg=p.stdout)
            self.assertTrue((out / "m17_a_to_b_gate_report.json").exists())

    def test_m17_no_go_critical_alert(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            daily = out / "daily_reports"
            end_date = "20260125"
            end_dt = datetime.strptime(end_date, "%Y%m%d")
            for i in range(3):
                ds = (end_dt - timedelta(days=i)).strftime("%Y%m%d")
                _write_json(daily / f"daily_summary_{ds}.json", {"date": ds, "gate_ok": True})

            day0 = datetime.strptime(end_date, "%Y%m%d")
            start = day0.replace(hour=0, minute=0, second=0, microsecond=0)
            _append_jsonl(out / "alerts.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=1)), "kind": "system_error", "status": "FAIL", "note": "OOM", "severity": "CRITICAL"})
            _append_jsonl(out / "executor_events.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=3)), "kind": "ORDER_FINAL_STATE"})

            cfg = out / "m17_cfg.json"
            _write_json(cfg, {"stability": {"required_consecutive_days": 3}, "alerts": {"critical_alerts_cap": 0}})

            env = dict(os.environ)
            env["OUTPUT_DIR"] = str(out)
            p = subprocess.run(
                [os.environ.get("PYTHON", "python"), "-m", "tools.m17_a_to_b_gate", "--output-dir", str(out), "--cfg", str(cfg), "--date", end_date],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertNotEqual(p.returncode, 0, msg=p.stdout)

    def test_m17_no_go_only_reduce_exceeded(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            daily = out / "daily_reports"
            end_date = "20260125"
            end_dt = datetime.strptime(end_date, "%Y%m%d")
            for i in range(3):
                ds = (end_dt - timedelta(days=i)).strftime("%Y%m%d")
                _write_json(daily / f"daily_summary_{ds}.json", {"date": ds, "gate_ok": True})

            day0 = datetime.strptime(end_date, "%Y%m%d")
            start = day0.replace(hour=0, minute=0, second=0, microsecond=0)
            for i in range(3):
                _append_jsonl(out / "risk_events.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=1 + i)), "new_mode": "ONLY_REDUCE", "reason": "x"})
            _append_jsonl(out / "executor_events.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=3)), "kind": "ORDER_FINAL_STATE"})

            cfg = out / "m17_cfg.json"
            _write_json(
                cfg,
                {"stability": {"required_consecutive_days": 3}, "risk_events": {"halt_transitions_cap_per_day": 0, "only_reduce_transitions_cap_per_day": 2}},
            )

            env = dict(os.environ)
            env["OUTPUT_DIR"] = str(out)
            p = subprocess.run(
                [os.environ.get("PYTHON", "python"), "-m", "tools.m17_a_to_b_gate", "--output-dir", str(out), "--cfg", str(cfg), "--date", end_date],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertNotEqual(p.returncode, 0, msg=p.stdout)

    def test_m17_rolling_48h_go_smoke(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            daily = out / "daily_reports"
            end_date = "20260125"
            _write_json(daily / f"daily_summary_{end_date}.json", {"date": end_date, "gate_ok": True})

            now = datetime.now(timezone.utc)
            now_ms = int(now.timestamp() * 1000)
            start = now - timedelta(hours=2)
            _append_jsonl(out / "executor_events.jsonl", {"ts_ms": _utc_ms(start), "kind": "ORDER_FINAL_STATE"})
            _append_jsonl(out / "executor_events.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=1)), "kind": "ORDER_FINAL_STATE"})
            _append_jsonl(out / "alerts.jsonl", {"ts_ms": now_ms - 60_000, "kind": "info", "status": "OK"})
            _append_jsonl(out / "risk_events.jsonl", {"ts_ms": now_ms - 120_000, "new_mode": "NORMAL", "reason": "ok"})

            cfg = out / "m17_cfg.json"
            _write_json(
                cfg,
                {
                    "window_mode": "rolling",
                    "window_hours": 48,
                    "max_critical": 0,
                    "max_halt": 0,
                    "max_only_reduce": 4,
                    "require_latest_gate_ok": True,
                    "executor_events": {"require_non_empty": True, "min_events_in_window": 2, "min_span_minutes": 30, "require_recent_minutes": 9999},
                },
            )

            env = dict(os.environ)
            env["OUTPUT_DIR"] = str(out)
            p = subprocess.run(
                [os.environ.get("PYTHON", "python"), "-m", "tools.m17_a_to_b_gate", "--output-dir", str(out), "--cfg", str(cfg), "--date", end_date],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertEqual(p.returncode, 0, msg=p.stdout)

    def test_m17_rolling_48h_no_go_halt(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            daily = out / "daily_reports"
            end_date = "20260125"
            _write_json(daily / f"daily_summary_{end_date}.json", {"date": end_date, "gate_ok": True})

            now = datetime(2026, 1, 26, 3, 0, 0, tzinfo=timezone.utc)
            now_ms = int(now.timestamp() * 1000)
            _append_jsonl(out / "executor_events.jsonl", {"ts_ms": now_ms - 60_000, "kind": "ORDER_FINAL_STATE"})
            _append_jsonl(out / "executor_events.jsonl", {"ts_ms": now_ms - 30_000, "kind": "ORDER_FINAL_STATE"})
            _append_jsonl(out / "risk_events.jsonl", {"ts_ms": now_ms - 120_000, "new_mode": "HALT", "reason": "x"})

            cfg = out / "m17_cfg.json"
            _write_json(cfg, {"window_mode": "rolling", "window_hours": 48, "max_critical": 0, "max_halt": 0, "max_only_reduce": 4, "require_latest_gate_ok": True})

            env = dict(os.environ)
            env["OUTPUT_DIR"] = str(out)
            p = subprocess.run(
                [os.environ.get("PYTHON", "python"), "-m", "tools.m17_a_to_b_gate", "--output-dir", str(out), "--cfg", str(cfg), "--date", end_date],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertNotEqual(p.returncode, 0, msg=p.stdout)


if __name__ == "__main__":
    unittest.main()
