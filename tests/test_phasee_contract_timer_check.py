import contextlib
import io
import json
import unittest


class TestPhaseEContractsTimerCheck(unittest.TestCase):
    def test_contracts_timer_check_passes(self):
        from tools.phasee_contract_timer_check import main as check_main

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            rc = int(check_main([]))
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertTrue(bool(payload.get("ok")))


if __name__ == "__main__":
    unittest.main()
