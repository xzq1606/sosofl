import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


class TestMcpServer(unittest.TestCase):
    def test_safe_path_blocks_outside_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            os.environ["MCP_ROOT"] = str(root)
            os.environ["MCP_SAFE_MODE"] = "1"
            os.environ.pop("MCP_ALLOW_PATHS", None)
            import tools.mcp_server as m

            importlib.reload(m)
            outside = (root.parent / "outside.txt").as_posix()
            with self.assertRaises(PermissionError):
                m._safe_path(outside)

    def test_safe_path_allows_allow_paths(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            outside = root.parent / "outside.txt"
            outside.write_text("secret\n", encoding="utf-8")
            os.environ["MCP_ROOT"] = str(root)
            os.environ["MCP_SAFE_MODE"] = "1"
            os.environ["MCP_ALLOW_PATHS"] = str(root.parent)
            import tools.mcp_server as m

            importlib.reload(m)
            p = m._safe_path(outside.as_posix())
            self.assertEqual(p, outside.resolve())
            out = m._read_file({"path": outside.as_posix(), "offset": 0, "max_bytes": 100})
            self.assertTrue(str(out["path"]).endswith("/outside.txt"))

    def test_read_range_respects_limits(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            p = root / "a.txt"
            p.write_text("hello\nworld\n", encoding="utf-8")
            os.environ["MCP_ROOT"] = str(root)
            os.environ["MCP_SAFE_MODE"] = "1"
            os.environ["MCP_MAX_READ_BYTES"] = "5"
            os.environ.pop("MCP_ALLOW_PATHS", None)
            import tools.mcp_server as m

            importlib.reload(m)
            out = m._read_file({"path": "a.txt", "offset": 0, "max_bytes": 5})
            self.assertEqual(out["bytes_read"], 5)
            self.assertTrue(out["text"].startswith("hello"))

    def test_safe_mode_run_blocks_python(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            os.environ["MCP_ROOT"] = str(root)
            os.environ["MCP_SAFE_MODE"] = "1"
            os.environ.pop("MCP_ALLOW_PATHS", None)
            import tools.mcp_server as m

            importlib.reload(m)
            with self.assertRaises(PermissionError):
                m._run_command({"command": "python -c \"print(1)\""})

    def test_safe_mode_run_allows_cat(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            os.environ["MCP_ROOT"] = str(root)
            os.environ["MCP_SAFE_MODE"] = "1"
            os.environ.pop("MCP_ALLOW_PATHS", None)
            import tools.mcp_server as m

            importlib.reload(m)
            with mock.patch.object(m.subprocess, "run") as run:
                run.return_value = mock.Mock(returncode=0, stdout="ok\n")
                res = m._run_command({"command": "cat a.txt", "cwd": "."})
                self.assertEqual(res["returncode"], 0)
                self.assertIn("ok", res["stdout"])

    def test_journalctl_unit_allowlist(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            os.environ["MCP_ROOT"] = str(root)
            os.environ["MCP_SAFE_MODE"] = "1"
            os.environ["MCP_JOURNALCTL_UNITS"] = "quant-sosofl-*.service"
            os.environ.pop("MCP_ALLOW_PATHS", None)
            import tools.mcp_server as m

            importlib.reload(m)
            with mock.patch.object(m.subprocess, "run") as run:
                run.return_value = mock.Mock(returncode=0, stdout="ok\n")
                m._run_command({"command": "journalctl -u quant-sosofl-foo.service -n 1 --no-pager"})
            with self.assertRaises(PermissionError):
                m._run_command({"command": "journalctl -u evil.service -n 1 --no-pager"})

    def test_safe_mode_cat_blocks_existing_outside_root(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            outside = root.parent / "outside.txt"
            outside.write_text("secret\n", encoding="utf-8")
            os.environ["MCP_ROOT"] = str(root)
            os.environ["MCP_SAFE_MODE"] = "1"
            os.environ.pop("MCP_ALLOW_PATHS", None)
            import tools.mcp_server as m

            importlib.reload(m)
            with self.assertRaises(PermissionError):
                m._run_command({"command": f"cat {outside.as_posix()}", "cwd": "."})

    def test_fs_grep_finds_lines(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            (root / "a.txt").write_text("Hello\nworld\nHELLO\n", encoding="utf-8")
            os.environ["MCP_ROOT"] = str(root)
            os.environ["MCP_SAFE_MODE"] = "1"
            os.environ["MCP_MAX_READ_BYTES"] = "1048576"
            os.environ.pop("MCP_ALLOW_PATHS", None)
            import tools.mcp_server as m

            importlib.reload(m)
            out = m._grep_file({"path": "a.txt", "pattern": "hello", "ignore_case": True, "max_lines": 10})
            self.assertEqual(out["path"], "a.txt")
            self.assertGreaterEqual(out["match_count"], 2)
            self.assertEqual(out["matches"][0]["line_no"], 1)

    def test_systemctl_status_unit_allowlist(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            os.environ["MCP_ROOT"] = str(root)
            os.environ["MCP_SAFE_MODE"] = "1"
            os.environ["MCP_JOURNALCTL_UNITS"] = "quant-sosofl-*.service"
            os.environ.pop("MCP_ALLOW_PATHS", None)
            import tools.mcp_server as m

            importlib.reload(m)
            with mock.patch.object(m.subprocess, "run") as run:
                run.return_value = mock.Mock(returncode=3, stdout="inactive\n")
                out = m._systemctl_status({"unit": "quant-sosofl-foo.service"})
                self.assertEqual(out["unit"], "quant-sosofl-foo.service")
                self.assertEqual(out["returncode"], 3)
            with self.assertRaises(PermissionError):
                m._systemctl_status({"unit": "evil.service"})

    def test_repo_update_not_git_repo(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            os.environ["MCP_ROOT"] = str(root)
            os.environ["MCP_SAFE_MODE"] = "1"
            os.environ.pop("MCP_ALLOW_PATHS", None)
            import tools.mcp_server as m

            importlib.reload(m)
            with self.assertRaises(ValueError):
                m._repo_update({})


if __name__ == "__main__":
    unittest.main()
