import os
import unittest


class TestLockDirContract(unittest.TestCase):
    def test_relative_output_dir_uses_stable_lock_dir(self):
        from tools.runtime_env import get_lock_dir, get_repo_root

        env = {"OUTPUT_DIR": "runs/20260118_000000_dummy"}
        lock_dir = get_lock_dir(env=env)
        expected = str(get_repo_root() / ".locks")
        self.assertEqual(lock_dir.replace("\\", "/"), expected.replace("\\", "/"))

    def test_lock_dir_env_override(self):
        from tools.runtime_env import get_lock_dir

        env = {"OUTPUT_DIR": "runs/abc", "LOCK_DIR": "/tmp/quant-sosofl-locks"}
        self.assertEqual(get_lock_dir(env=env), "/tmp/quant-sosofl-locks")

    def test_absolute_output_dir_defaults_to_output_dir(self):
        from tools.runtime_env import get_lock_dir

        env = {"OUTPUT_DIR": os.path.abspath("reports")}
        self.assertEqual(get_lock_dir(env=env).replace("\\", "/"), env["OUTPUT_DIR"].replace("\\", "/"))


if __name__ == "__main__":
    unittest.main()

