import unittest


class TestPhaseEDecisionSummary(unittest.TestCase):
    def test_build_decision_summary(self):
        import tools.phase_e_pipeline_controller as ctl

        bundle = {
            "ts_ms": 123,
            "output_dir": "/x",
            "stage": "LIVE",
            "decision": "NO_GO",
            "action": "HOLD",
            "reasons": ["alpha_canary_gate_no_go"],
            "suggested_actions": [{"action": "DO_NOT_UPGRADE", "reason": "a_to_b_gate_ok=false"}],
            "refs": {"production_gate_report": "/x/acceptance_runs/run_1/production_gate_report.json"},
        }
        s = ctl.build_decision_summary(bundle)
        self.assertEqual(str(s.get("schema")), "phase_e_decision_summary_v1")
        self.assertEqual(str(s.get("decision")), "NO_GO")
        self.assertIn("headline", s)
        self.assertTrue(isinstance(s.get("why"), list))
        self.assertTrue(isinstance(s.get("next_actions"), list))
        self.assertTrue(isinstance(s.get("refs"), list))

