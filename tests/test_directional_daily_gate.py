import unittest
from pathlib import Path
import tempfile
import json


class TestDirectionalDailyGate(unittest.TestCase):
    def test_detect_production_gate_profile_prefers_env(self):
        import tools.directional_daily_gate as dg

        with tempfile.TemporaryDirectory() as d:
            run_dir = Path(d)
            env = {"PHASEE_PRODUCTION_GATE_PROFILE": "rollout_5k"}
            self.assertEqual(dg._detect_production_gate_profile(run_dir, env), "rollout_5k")

    def test_detect_production_gate_profile_from_acceptance_state(self):
        import tools.directional_daily_gate as dg

        with tempfile.TemporaryDirectory() as d:
            run_dir = Path(d)
            (run_dir / "acceptance_state.json").write_text(json.dumps({"profile": "rollout_15k"}) + "\n", encoding="utf-8")
            env = {}
            self.assertEqual(dg._detect_production_gate_profile(run_dir, env), "rollout_15k")
