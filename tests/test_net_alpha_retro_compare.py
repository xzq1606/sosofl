import json
import tempfile
import unittest
from pathlib import Path


class TestNetAlphaRetroCompare(unittest.TestCase):
    def test_build_report_works_with_empty_details(self):
        import tools.net_alpha_retro_compare as rc

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            rep = rc.build_report(str(out), cfg_cost_weight_alt=0.3)
            self.assertIn("weights_current", rep)
            self.assertIn("weights_alt", rep)
            self.assertIsInstance(rep.get("top_changes"), list)


if __name__ == "__main__":
    unittest.main()

