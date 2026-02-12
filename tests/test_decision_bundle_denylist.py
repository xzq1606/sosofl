import sys
import unittest
from pathlib import Path


class TestDecisionBundleDenylist(unittest.TestCase):
    def test_oneclick_resume_denies_do_not_resume_action(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.oneclick_resume as resume

        ok, detail = resume._decision_bundle_allows_apply(
            {
                "ts_ms": 1,
                "decision": "GO",
                "action": "CONTINUE",
                "freeze_change": False,
                "suggested_actions": [{"action": "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO"}],
            },
            gate_recent_ok=False,
        )
        self.assertFalse(ok)
        self.assertIn("DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO", detail)

        ok2, detail2 = resume._decision_bundle_allows_apply(
            {
                "ts_ms": 1,
                "decision": "GO",
                "action": "CONTINUE",
                "freeze_change": False,
                "suggested_actions": [{"action": "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO"}],
            },
            gate_recent_ok=True,
        )
        self.assertTrue(ok2)
        self.assertEqual(detail2, "PASS")


if __name__ == "__main__":
    unittest.main()
