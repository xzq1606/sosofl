import json
import os
import subprocess
import tempfile
import time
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


class TestM16PhaseEUpgradeGate(unittest.TestCase):
    def test_m16_go_smoke(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            daily = out / "daily_reports"
            date = "20260125"
            end_dt = datetime.strptime(date, "%Y%m%d")
            for i in range(5):
                ds = (end_dt - timedelta(days=i)).strftime("%Y%m%d")
                _write_json(
                    daily / f"daily_summary_{ds}.json",
                    {"date": ds, "gate_ok": True},
                )

            now_dt = datetime.strptime(date, "%Y%m%d")
            start_dt = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
            _write_json(
                daily / f"m5_exec_quality_report_{date}.json",
                {"counts": {"orders": 100}, "adverse_slippage_bps": {"mean": 5.0}},
            )
            _append_jsonl(out / "executor_events.jsonl", {"ts_ms": _utc_ms(start_dt + timedelta(hours=1)), "kind": "ORDER_FINAL_STATE"})
            _append_jsonl(out / "executor_events.jsonl", {"ts_ms": _utc_ms(start_dt + timedelta(hours=2)), "kind": "ORDER_FINAL_STATE"})

            _append_jsonl(out / "risk_events.jsonl", {"ts_ms": _utc_ms(start_dt + timedelta(hours=3)), "new_mode": "ONLY_REDUCE", "reason": "x"})
            _append_jsonl(out / "risk_events.jsonl", {"ts_ms": _utc_ms(start_dt + timedelta(hours=4)), "new_mode": "ONLY_REDUCE", "reason": "y"})

            cfg = out / "m16_cfg.json"
            _write_json(
                cfg,
                {
                    "version": 1,
                    "stability": {"required_consecutive_days": 7, "field": "gate_ok", "require_calendar_consecutive": True},
                    "exec_quality": {"error_rate_cap": 0.0001, "slippage_mean_bps_cap": 1.0},
                    "risk_events": {"only_reduce_transitions_cap": 0, "halt_transitions_cap": 0, "window": "utc_day"},
                },
            )

            env = dict(os.environ)
            env["OUTPUT_DIR"] = str(out)
            env["ACCEPTANCE_PROFILE"] = "test_kpi_overlay"
            p = subprocess.run(
                [os.environ.get("PYTHON", "python"), "-m", "tools.m16_phase_e_upgrade_gate", "--output-dir", str(out), "--cfg", str(cfg), "--date", date],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertEqual(p.returncode, 0, msg=p.stdout)
            self.assertTrue((out / "m16_phase_e_upgrade_report.json").exists())

    def test_m16_no_go_missing_history(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            daily = out / "daily_reports"
            date = "20260125"
            end_dt = datetime.strptime(date, "%Y%m%d")
            for i in range(4):
                ds = (end_dt - timedelta(days=i)).strftime("%Y%m%d")
                _write_json(daily / f"daily_summary_{ds}.json", {"date": ds, "gate_ok": True})

            cfg = out / "m16_cfg.json"
            _write_json(cfg, {"stability": {"required_consecutive_days": 5}})
            env = dict(os.environ)
            env["OUTPUT_DIR"] = str(out)
            p = subprocess.run(
                [os.environ.get("PYTHON", "python"), "-m", "tools.m16_phase_e_upgrade_gate", "--output-dir", str(out), "--cfg", str(cfg), "--date", date],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertNotEqual(p.returncode, 0, msg=p.stdout)

    def test_m16_no_go_risk_and_exec_quality(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            daily = out / "daily_reports"
            date = "20260125"
            end_dt = datetime.strptime(date, "%Y%m%d")
            for i in range(5):
                ds = (end_dt - timedelta(days=i)).strftime("%Y%m%d")
                _write_json(daily / f"daily_summary_{ds}.json", {"date": ds, "gate_ok": True})

            day0 = datetime.strptime(date, "%Y%m%d")
            start = day0.replace(hour=0, minute=0, second=0, microsecond=0)
            _write_json(daily / f"m5_exec_quality_report_{date}.json", {"counts": {"orders": 10}, "adverse_slippage_bps": {"mean": 12.0}})
            for i in range(3):
                _append_jsonl(out / "executor_events.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=1 + i)), "kind": "ORDER_ERROR"})

            _append_jsonl(out / "risk_events.jsonl", {"ts_ms": _utc_ms(start + timedelta(hours=2)), "new_mode": "HALT", "reason": "recon_error"})

            cfg = out / "m16_cfg.json"
            _write_json(
                cfg,
                {
                    "stability": {"required_consecutive_days": 5},
                    "exec_quality": {"error_rate_cap": 0.01, "slippage_mean_bps_cap": 10.0},
                    "risk_events": {"only_reduce_transitions_cap": 2, "halt_transitions_cap": 0},
                },
            )
            env = dict(os.environ)
            env["OUTPUT_DIR"] = str(out)
            p = subprocess.run(
                [os.environ.get("PYTHON", "python"), "-m", "tools.m16_phase_e_upgrade_gate", "--output-dir", str(out), "--cfg", str(cfg), "--date", date],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            self.assertNotEqual(p.returncode, 0, msg=p.stdout)


if __name__ == "__main__":
    unittest.main()
