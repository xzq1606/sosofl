import unittest


class TestExecutorLoopTiming(unittest.TestCase):
    def test_compute_sleep_before_deadline(self):
        from run_executor_loop import _compute_sleep_and_next_deadline

        sleep_sec, next_deadline = _compute_sleep_and_next_deadline(110.0, 102.0, 10.0)
        self.assertAlmostEqual(sleep_sec, 8.0, places=6)
        self.assertAlmostEqual(next_deadline, 110.0, places=6)

    def test_compute_sleep_after_deadline(self):
        from run_executor_loop import _compute_sleep_and_next_deadline

        sleep_sec, next_deadline = _compute_sleep_and_next_deadline(110.0, 120.0, 10.0)
        self.assertAlmostEqual(sleep_sec, 0.0, places=6)
        self.assertAlmostEqual(next_deadline, 120.0, places=6)

    def test_schedule_aligns_to_period_when_runtime_small(self):
        from run_executor_loop import _compute_sleep_and_next_deadline

        period = 10.0
        runtimes = [2.0, 2.0, 2.0, 2.0]
        next_deadline = 0.0
        t = 0.0
        starts = []
        for rt in runtimes:
            starts.append(t)
            t += rt
            next_deadline += period
            sleep_sec, next_deadline = _compute_sleep_and_next_deadline(next_deadline, t, period)
            t += sleep_sec

        self.assertEqual(starts, [0.0, 10.0, 20.0, 30.0])

    def test_schedule_does_not_add_extra_period_after_overrun(self):
        from run_executor_loop import _compute_sleep_and_next_deadline

        period = 10.0
        runtimes = [12.0, 12.0, 12.0]
        next_deadline = 0.0
        t = 0.0
        starts = []
        for rt in runtimes:
            starts.append(t)
            t += rt
            next_deadline += period
            sleep_sec, next_deadline = _compute_sleep_and_next_deadline(next_deadline, t, period)
            t += sleep_sec

        self.assertEqual(starts, [0.0, 12.0, 24.0])


if __name__ == "__main__":
    unittest.main()

