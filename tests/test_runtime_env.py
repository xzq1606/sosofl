import os
import unittest


class TestRuntimeEnv(unittest.TestCase):
    def test_get_output_dir_default(self):
        from tools.runtime_env import get_output_dir

        self.assertEqual(get_output_dir(env={}, default="reports"), "reports")

    def test_get_output_dir_strip(self):
        from tools.runtime_env import get_output_dir

        self.assertEqual(get_output_dir(env={"OUTPUT_DIR": "  x  "}), "x")

    def test_apply_env_overlay_no_override(self):
        from tools.runtime_env import apply_env_overlay

        base = {"A": "1", "B": ""}
        overlay = {"A": "2", "B": "3", "C": "4"}
        merged = apply_env_overlay(base, overlay, override_existing=False)
        self.assertEqual(merged["A"], "1")
        self.assertEqual(merged["B"], "3")
        self.assertEqual(merged["C"], "4")

    def test_apply_env_overlay_override(self):
        from tools.runtime_env import apply_env_overlay

        base = {"A": "1"}
        overlay = {"A": "2"}
        merged = apply_env_overlay(base, overlay, override_existing=True)
        self.assertEqual(merged["A"], "2")

    def test_require_output_dir_strict_allows_reports_under_repo(self):
        from tools.runtime_env import get_repo_root, require_output_dir

        out = str(get_repo_root() / "reports")
        got = require_output_dir(env={"OUTPUT_DIR_STRICT": "1", "OUTPUT_DIR": out})
        self.assertEqual(got, out)

    def test_require_output_dir_strict_rejects_other_repo_subdirs(self):
        from tools.runtime_env import get_repo_root, require_output_dir

        bad = str(get_repo_root() / "configs")
        with self.assertRaises(ValueError):
            require_output_dir(env={"OUTPUT_DIR_STRICT": "1", "OUTPUT_DIR": bad})


if __name__ == "__main__":
    unittest.main()
