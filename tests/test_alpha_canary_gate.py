import json
import tempfile
import unittest
from pathlib import Path


class TestAlphaCanaryGate(unittest.TestCase):
    def test_gate_ok_path(self):
        from tools.alpha_canary_gate import build_report

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "execute_plan_result.json").write_text(json.dumps({"dry_run": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"pause_entries": False}, ensure_ascii=False), encoding="utf-8")
            (out / "plan_publish_report.json").write_text(
                json.dumps({"published": {"active_execution_plan": str(out / "execution_plan_20260101.csv")}}, ensure_ascii=False),
                encoding="utf-8",
            )
            (out / "execution_plan_20260101.csv").write_text("Symbol,Weight\nBTC/USDT,0.4\nETH/USDT,0.3\nXRP/USDT,0.3\n", encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")

            ar = out / "acceptance_runs" / "20260101_000000"
            ar.mkdir(parents=True, exist_ok=True)
            (ar / "production_gate_report.json").write_text(json.dumps({"ok": True, "failed": []}, ensure_ascii=False), encoding="utf-8")
            ar2 = out / "acceptance_runs" / "20260102_000000"
            ar2.mkdir(parents=True, exist_ok=True)
            (ar2 / "production_gate_report.json").write_text(json.dumps({"ok": True, "failed": []}, ensure_ascii=False), encoding="utf-8")
            ar3 = out / "acceptance_runs" / "20260103_000000"
            ar3.mkdir(parents=True, exist_ok=True)
            (ar3 / "production_gate_report.json").write_text(json.dumps({"ok": True, "failed": []}, ensure_ascii=False), encoding="utf-8")
            ar4 = out / "acceptance_runs" / "20260104_000000"
            ar4.mkdir(parents=True, exist_ok=True)
            (ar4 / "production_gate_report.json").write_text(json.dumps({"ok": True, "failed": []}, ensure_ascii=False), encoding="utf-8")

            rep = build_report(str(out), cfg_path=str(Path("configs/alpha_canary_gate_policy.json").resolve()))
            self.assertTrue(bool(rep.get("ok", False)))

