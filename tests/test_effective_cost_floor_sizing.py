import unittest


class TestEffectiveCostFloorSizing(unittest.TestCase):
    def test_compute_size_mult(self):
        from tools.effective_cost_floor_report import compute_size_mult

        self.assertAlmostEqual(compute_size_mult(effective_cost_floor_bps=7.0, warn_bps=8.0, critical_bps=12.0, min_mult=0.25), 1.0, places=9)
        self.assertAlmostEqual(compute_size_mult(effective_cost_floor_bps=12.0, warn_bps=8.0, critical_bps=12.0, min_mult=0.25), 0.25, places=9)
        mid = compute_size_mult(effective_cost_floor_bps=10.0, warn_bps=8.0, critical_bps=12.0, min_mult=0.25)
        self.assertTrue(0.25 < float(mid) < 1.0)

