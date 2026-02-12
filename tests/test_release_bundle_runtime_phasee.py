import json
import tempfile
import unittest
import zipfile
from pathlib import Path


class TestReleaseBundleRuntimePhaseE(unittest.TestCase):
    def test_runtime_phasee_bundle_excludes_docs_and_tests(self):
        import tools.release_bundle as rb

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td).resolve()
            rc = rb.main(["--mode", "runtime_phasee", "--out-dir", out_dir.as_posix(), "--release-name", "runtime_phasee_test"])
            self.assertEqual(rc, 0)

            rel = out_dir / "runtime_phasee_test"
            meta = json.loads((rel / "release_meta.json").read_text(encoding="utf-8"))
            zip_path = Path(meta["package"]["path"]).resolve()
            self.assertTrue(zip_path.exists())

            sha_txt = (rel / "sha256sum.txt").read_text(encoding="utf-8", errors="ignore")
            self.assertNotIn("REPO_CONTENT_HASH", sha_txt)

            with zipfile.ZipFile(zip_path, "r") as zf:
                names = zf.namelist()
            self.assertTrue(names)
            self.assertFalse(any(n.startswith("docs/") for n in names))
            self.assertFalse(any(n.startswith("tests/") for n in names))
