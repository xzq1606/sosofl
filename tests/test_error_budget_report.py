import json
import tempfile
import time
import unittest
from pathlib import Path


class TestErrorBudgetReport(unittest.TestCase):
    def test_freeze_change_on_exec_error_rate(self):
        from tools.error_budget_report import build_report

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            out_dir = root / "out"
            out_dir.mkdir(parents=True, exist_ok=True)

            now_ms = int(time.time() * 1000)
            run_dir = out_dir / "acceptance_runs" / "20260101_000000_test"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "production_gate_report.json").write_text(
                json.dumps({"ts_ms": now_ms, "ok": True, "failed": [], "profile": "rollout_100"}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

            (out_dir / "executor_events.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"ts_ms": now_ms - 1000, "kind": "ORDER_FINAL_STATE", "timed_out": False}),
                        json.dumps({"ts_ms": now_ms - 900, "kind": "ORDER_FINAL_STATE", "timed_out": False}),
                        json.dumps({"ts_ms": now_ms - 800, "kind": "ORDER_ERROR"}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            cfg = {
                "version": 2,
                "window_hours": 24.0,
                "burn_windows_hours": [1.0, 24.0],
                "gate_runs_lookback": 12,
                "gate_ok_rate_min": 0.9,
                "ignore_only_reduce_reason_substrings": ["FORCED"],
                "ignore_only_reduce_reasons_exact": [],
                "max_real_only_reduce_events": 0,
                "max_halt_events": 0,
                "exec": {"min_order_final_state_count": 0, "max_order_error_rate": 0.0, "max_timeout_order_rate": 1.0},
            }
            cfg_path = root / "cfg.json"
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            rep = build_report(str(out_dir), str(cfg_path))
            self.assertTrue(bool(rep.get("freeze_change", False)))
            self.assertTrue(any("order_error_rate" in str(x) for x in rep.get("freeze_reasons", [])))

    def test_freeze_change_on_redlines(self):
        from tools.error_budget_report import build_report

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            out_dir = root / "out"
            out_dir.mkdir(parents=True, exist_ok=True)
            now_ms = int(time.time() * 1000)
            run_dir = out_dir / "acceptance_runs" / "20260101_000000_test"
            run_dir.mkdir(parents=True, exist_ok=True)
            (run_dir / "production_gate_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True, "failed": []}, ensure_ascii=False) + "\n", encoding="utf-8")
            (out_dir / "exec_quality_redline_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": False}, ensure_ascii=False), encoding="utf-8")
            (out_dir / "cost_deviation_redline_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True}, ensure_ascii=False), encoding="utf-8")
            cfg = {
                "version": 2,
                "burn_windows_hours": [24.0],
                "gate": {"runs_lookback": 12, "ok_rate_min": 0.0},
                "risk": {"max_real_only_reduce_events": 999, "max_halt_events": 999, "ignore_only_reduce_reason_substrings": [], "ignore_only_reduce_reasons_exact": []},
                "exec": {"min_order_final_state_count": 0, "max_order_error_rate": 1.0, "max_timeout_order_rate": 1.0},
                "redlines": {"enabled": True, "allow_missing": False, "require_exec_quality_ok": True, "require_cost_deviation_ok": True, "max_age_sec": 999999},
            }
            cfg_path = root / "cfg.json"
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            rep = build_report(str(out_dir), str(cfg_path))
            self.assertTrue(bool(rep.get("freeze_change", False)))
            self.assertTrue(any("redline_exec_quality_no_go" == str(x) for x in rep.get("freeze_reasons", [])))
