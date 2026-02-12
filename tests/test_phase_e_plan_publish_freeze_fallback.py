import json
import tempfile
import unittest
from pathlib import Path


class TestPhaseEPlanPublishFreezeFallback(unittest.TestCase):
    def test_freeze_forces_baseline(self):
        import sys
        import types

        import tools.phase_e_plan_publish as mod

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": True}, ensure_ascii=False), encoding="utf-8")
            wl = out / "wl.csv"
            wl.write_text("Symbol\nBTC/USDT\nETH/USDT\n", encoding="utf-8")

            def fake_baseline_main():
                stage_dir = Path(sys.argv[sys.argv.index("--output-dir") + 1])
                stage_dir.mkdir(parents=True, exist_ok=True)
                date = "20260101"
                (stage_dir / f"execution_plan_{date}.csv").write_text("Symbol,Weight,Capital,Leverage,Mode\n", encoding="utf-8")
                return 0

            def fake_alpha_main():
                raise AssertionError("alpha should not run when freeze_change=true")

            k1 = "tools.generate_directional_short_plan"
            k2 = "tools.generate_directional_short_perp_plan"
            old1 = sys.modules.get(k1)
            old2 = sys.modules.get(k2)
            sys.modules[k1] = types.SimpleNamespace(main=fake_baseline_main)
            sys.modules[k2] = types.SimpleNamespace(main=fake_alpha_main)

            old_argv = list(sys.argv)
            try:
                sys.argv = [
                    "tools/phase_e_plan_publish.py",
                    "--output-dir",
                    str(out),
                    "--strategy",
                    "auto",
                    "--whitelist-csv",
                    str(wl),
                    "--max-positions",
                    "2",
                ]
                mod.main()
                rep = json.loads((out / "plan_publish_report.json").read_text(encoding="utf-8"))
                self.assertEqual(str(rep.get("strategy")), "baseline")
            finally:
                sys.argv = old_argv
                if old1 is None:
                    sys.modules.pop(k1, None)
                else:
                    sys.modules[k1] = old1
                if old2 is None:
                    sys.modules.pop(k2, None)
                else:
                    sys.modules[k2] = old2
