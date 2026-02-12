import json
import tarfile
import tempfile
import unittest
from pathlib import Path


class TestPackPhaseEEvidence(unittest.TestCase):
    def test_pack_includes_decision_bundle_refs(self):
        import tools.pack_phasee_evidence as packer

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "a.json").write_text(json.dumps({"ok": True}), encoding="utf-8")
            (out / "b.json").write_text(json.dumps({"ok": True}), encoding="utf-8")
            (out / "pipeline_report.json").write_text(json.dumps({"ok": True}), encoding="utf-8")
            (out / "decision_bundle.json").write_text(
                json.dumps({"schema": "phase_e_decision_bundle_v1", "refs": {"a": (out / "a.json").as_posix(), "b": "b.json"}}, ensure_ascii=False),
                encoding="utf-8",
            )

            rep = packer.pack(str(out), run_id=None)
            self.assertTrue(rep.get("ok"))
            pack_path = Path(str(rep.get("pack_path")))
            self.assertTrue(pack_path.exists())

            with tarfile.open(str(pack_path), "r:gz") as tar:
                names = set(tar.getnames())
            self.assertTrue("decision_bundle.json" in names)
            self.assertTrue("pipeline_report.json" in names)
            self.assertTrue("a.json" in names)
            self.assertTrue("b.json" in names)

