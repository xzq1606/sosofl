import tempfile
import unittest
from pathlib import Path


class TestDirectionalPhaseEInitPlanGen(unittest.TestCase):
    def test_plan_gen_selects_alpha_module(self):
        import sys
        import types

        import tools.directional_phase_e_init as mod

        called = {"n": 0}

        def fake_main():
            called["n"] += 1
            out_dir = Path(sys.argv[sys.argv.index("--output-dir") + 1])
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            return 0

        fake = types.SimpleNamespace(main=fake_main)
        key = "tools.generate_trendshort_expiry_overlay_plan"
        old_mod = sys.modules.get(key, None)
        sys.modules[key] = fake

        old_argv = list(sys.argv)
        try:
            with tempfile.TemporaryDirectory() as d:
                run_dir = Path(d) / "run"
                sys.argv = [
                    "tools/directional_phase_e_init.py",
                    "--run-dir",
                    str(run_dir),
                    "--plan-gen",
                    "trendshort_expiry_overlay",
                    "--symbols",
                    "BTC/USDT,ETH/USDT",
                    "--max-positions",
                    "2",
                    "--total-capital-budget",
                    "123",
                    "--leverage",
                    "2.0",
                    "--executor-mode",
                    "dry_run",
                ]
                mod.main()
                self.assertEqual(int(called["n"]), 1)
                self.assertTrue((run_dir / "phase_e_config.json").exists())
        finally:
            sys.argv = old_argv
            if old_mod is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = old_mod
