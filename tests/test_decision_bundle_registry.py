import unittest


class TestDecisionBundleRegistry(unittest.TestCase):
    def test_merge_actions_dedup_and_guardrails(self):
        from tools.decision_bundle_registry import merge_actions

        out = merge_actions(
            [
                {"action": "CONFIRM_EXECUTION_PLAN", "reason": "x", "priority": 5, "guardrails": {"requires_apply": True}},
                {"action": "CONFIRM_EXECUTION_PLAN", "reason": "x", "priority": 80, "detail": ["a"], "guardrails": {"requires_gate_go": True}},
                {"action": "HOLD_UPGRADE", "reason": "y"},
            ]
        )
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0].get("action"), "CONFIRM_EXECUTION_PLAN")
        self.assertEqual(out[0].get("priority"), 80)
        g = out[0].get("guardrails") or {}
        self.assertEqual(g.get("requires_apply"), True)
        self.assertEqual(g.get("requires_gate_go"), True)

