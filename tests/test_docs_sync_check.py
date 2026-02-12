import subprocess
import tempfile
import unittest
from pathlib import Path
import contextlib
import io


def _git_available() -> bool:
    try:
        p = subprocess.run(["git", "--version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        return p.returncode == 0
    except Exception:
        return False


def _git(cwd: Path, args: list[str]) -> None:
    subprocess.run(["git", *args], cwd=str(cwd), check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


class TestDocsSyncCheck(unittest.TestCase):
    def test_code_change_requires_recent_changes_and_runbook(self):
        if not _git_available():
            raise unittest.SkipTest("git not available")

        from tools.docs_sync_check import main as docs_sync_main

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _git(root, ["init"])
            _git(root, ["config", "user.email", "test@example.com"])
            _git(root, ["config", "user.name", "test"])

            (root / "src").mkdir(parents=True, exist_ok=True)
            (root / "docs" / "handover").mkdir(parents=True, exist_ok=True)

            (root / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
            (root / "docs" / "phase_e_testnet_runbook.md").write_text("# runbook\n", encoding="utf-8")
            (root / "docs" / "handover" / "14_recent_changes_2026-02-08.md").write_text("# changes\n", encoding="utf-8")

            _git(root, ["add", "."])
            _git(root, ["commit", "-m", "init"])

            (root / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc = int(docs_sync_main(["--root", str(root)]))
            self.assertNotEqual(rc, 0)

            (root / "docs" / "handover" / "14_recent_changes_2026-02-08.md").write_text("# changes\n- updated\n", encoding="utf-8")
            (root / "docs" / "phase_e_testnet_runbook.md").write_text("# runbook\n\nupdated\n", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                rc2 = int(docs_sync_main(["--root", str(root)]))
            self.assertEqual(rc2, 0)


if __name__ == "__main__":
    unittest.main()
