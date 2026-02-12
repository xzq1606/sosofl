import json
import tempfile
import unittest
from pathlib import Path


class TestArtifactContractsOptional(unittest.TestCase):
    def test_optional_missing_is_ok(self):
        import tools.artifact_contracts_check as c

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            cfg = out / "contracts.json"
            cfg.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "contracts": [
                            {"name": "a", "path": "missing.json", "optional": True, "max_age_sec": 1, "ts_field": "ts_ms", "required_fields": ["x"]}
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rep = c.build_report(str(out), str(cfg))
            self.assertTrue(bool(rep.get("ok", False)))

    def test_required_missing_is_fail(self):
        import tools.artifact_contracts_check as c

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            cfg = out / "contracts.json"
            cfg.write_text(
                json.dumps({"version": 1, "contracts": [{"name": "a", "path": "missing.json"}]}, ensure_ascii=False),
                encoding="utf-8",
            )
            rep = c.build_report(str(out), str(cfg))
            self.assertFalse(bool(rep.get("ok", True)))

