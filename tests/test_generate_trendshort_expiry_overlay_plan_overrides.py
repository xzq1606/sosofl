import json
import tempfile
import unittest
from pathlib import Path


class TestGenerateTrendshortExpiryOverlayPlanOverrides(unittest.TestCase):
    def test_cli_overrides_modify_cfg(self):
        import os
        import sys

        import tools.generate_trendshort_expiry_overlay_plan as mod

        called = {"plan": None}

        def fake_build_plan(output_dir: str, cfg: dict, symbols: list[str]) -> dict:
            called["plan"] = cfg.get("plan", {})
            return {"ok": True, "execution_plan": str(Path(output_dir) / "execution_plan_20260101.csv")}

        old_build = mod.build_plan
        mod.build_plan = fake_build_plan

        old_argv = list(sys.argv)
        try:
            with tempfile.TemporaryDirectory() as d:
                out_dir = Path(d) / "out"
                cfg_path = Path(d) / "cfg.json"
                cfg_path.write_text(json.dumps({"plan": {"max_positions": 1, "total_capital_budget": 10, "leverage": 1.0, "executor_mode": "dry_run"}}, ensure_ascii=False), encoding="utf-8")
                sys.argv = [
                    "tools/generate_trendshort_expiry_overlay_plan.py",
                    "--output-dir",
                    str(out_dir),
                    "--cfg",
                    str(cfg_path),
                    "--symbols",
                    "BTC/USDT",
                    "--max-positions",
                    "2",
                    "--total-capital-budget",
                    "123",
                    "--leverage",
                    "2.5",
                    "--executor-mode",
                    "live",
                ]
                mod.main()
                plan = called["plan"] or {}
                self.assertEqual(int(plan.get("max_positions", 0)), 2)
                self.assertAlmostEqual(float(plan.get("total_capital_budget", 0.0)), 123.0, places=6)
                self.assertAlmostEqual(float(plan.get("leverage", 0.0)), 2.5, places=6)
                self.assertEqual(str(plan.get("executor_mode")), "live")
        finally:
            sys.argv = old_argv
            mod.build_plan = old_build

