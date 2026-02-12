import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


class TestPhaseEApplyEnvProfile(unittest.TestCase):
    def test_apply_profile_env_updates_env_file_and_writes_backup(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.phase_e_apply_env_profile as tool

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            env_path = root / "env.phase_e"
            env_path.write_text("BINANCE_TESTNET=1\nRISK_POLICY_PATH=configs/risk_policies/risk_policy_rollout_25k.json\n", encoding="utf-8")

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                sys.argv = ["phase_e_apply_env_profile.py", "--profile", "mainnet_dryrun", "--env-path", str(env_path), "--dry-run"]
                buf = StringIO()
                with redirect_stdout(buf):
                    rc = tool.main()
                payload = json.loads(buf.getvalue())
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 0)
            self.assertTrue(payload.get("dry_run"))
            self.assertTrue(env_path.read_text(encoding="utf-8").startswith("BINANCE_TESTNET=1"))

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                sys.argv = ["phase_e_apply_env_profile.py", "--profile", "mainnet_dryrun", "--env-path", str(env_path)]
                buf2 = StringIO()
                with redirect_stdout(buf2):
                    rc2 = tool.main()
                payload2 = json.loads(buf2.getvalue())
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc2, 0)
            self.assertFalse(payload2.get("dry_run"))
            txt = env_path.read_text(encoding="utf-8")
            self.assertIn("BINANCE_TESTNET=0", txt)
            self.assertIn("CONFIRM_EXECUTE_PLAN=0", txt)
            backups = list(root.glob("env.phase_e.bak_*"))
            self.assertTrue(bool(backups))

    def test_apply_profile_env_blocked_by_decision_bundle(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.phase_e_apply_env_profile as tool

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            env_path = root / "env.phase_e"
            env_path.write_text("BINANCE_TESTNET=1\n", encoding="utf-8")
            out_dir = root / "out"
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "decision_bundle.json").write_text(
                json.dumps({"ts_ms": 1, "decision": "NO_GO", "action": "BLOCK", "freeze_change": False, "suggested_actions": []}, ensure_ascii=False),
                encoding="utf-8",
            )

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                sys.argv = [
                    "phase_e_apply_env_profile.py",
                    "--profile",
                    "mainnet_dryrun",
                    "--env-path",
                    str(env_path),
                    "--output-dir",
                    str(out_dir),
                ]
                buf = StringIO()
                with redirect_stdout(buf):
                    rc = tool.main()
                payload = json.loads(buf.getvalue())
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertNotEqual(rc, 0)
            self.assertFalse(bool(payload.get("ok", True)))
            self.assertEqual(payload.get("error"), "decision_bundle_block")


if __name__ == "__main__":
    unittest.main()
