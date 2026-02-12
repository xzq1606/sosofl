import json
import tempfile
import unittest
from pathlib import Path


class TestLockAndPublishChain(unittest.TestCase):
    def test_lock_then_plan_publish_uses_locked_cfg(self):
        import sys
        import types

        import tools.lock_directional_short_perp_params as lockmod
        import tools.phase_e_plan_publish as pubmod

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "strategy_screening_report.json").write_text(
                json.dumps({"global_top": [{"fast": 12, "slow": 48, "min_spread_bps": 2.0, "symbols": 3, "sharpe_avg": 1.0, "total_return_avg": 0.2, "score": 0.1}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            base_cfg = out / "base.json"
            base_cfg.write_text(json.dumps({"signal": {"fast_window": 24, "slow_window": 72, "min_spread_bps_for_entry": 0.0}}, ensure_ascii=False), encoding="utf-8")

            old_argv = list(sys.argv)
            try:
                sys.argv = ["tools/lock_directional_short_perp_params.py", "--output-dir", str(out), "--screening-report", str(out / "strategy_screening_report.json"), "--base-cfg", str(base_cfg)]
                lockmod.main()
            finally:
                sys.argv = old_argv

            called = {"cfg": None}

            def fake_alpha_main():
                cfg_path = sys.argv[sys.argv.index("--cfg") + 1]
                called["cfg"] = cfg_path
                stage_dir = Path(sys.argv[sys.argv.index("--output-dir") + 1])
                stage_dir.mkdir(parents=True, exist_ok=True)
                (stage_dir / "execution_plan_20260101.csv").write_text("Symbol,Weight\nBTC/USDT,1.0\n", encoding="utf-8")
                return 0

            k_alpha = "tools.generate_directional_short_perp_plan"
            old_alpha = sys.modules.get(k_alpha)
            sys.modules[k_alpha] = types.SimpleNamespace(main=fake_alpha_main)

            k_base = "tools.generate_directional_short_plan"
            old_base = sys.modules.get(k_base)
            sys.modules[k_base] = types.SimpleNamespace(main=lambda: 0)

            try:
                old_argv2 = list(sys.argv)
                sys.argv = [
                    "tools/phase_e_plan_publish.py",
                    "--output-dir",
                    str(out),
                    "--strategy",
                    "alpha",
                    "--alpha-cfg",
                    "configs/directional_short_perp_plan_gen.json",
                    "--alpha-cfg-latest-locked",
                    "--symbols",
                    "BTC/USDT",
                ]
                pubmod.main()
                self.assertTrue(called["cfg"] is not None)
                self.assertIn("directional_short_perp_plan_gen_locked_", str(called["cfg"]))
            finally:
                sys.argv = old_argv2
                if old_alpha is None:
                    sys.modules.pop(k_alpha, None)
                else:
                    sys.modules[k_alpha] = old_alpha
                if old_base is None:
                    sys.modules.pop(k_base, None)
                else:
                    sys.modules[k_base] = old_base
