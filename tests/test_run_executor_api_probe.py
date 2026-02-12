import unittest


class TestRunExecutorApiProbe(unittest.TestCase):
    def test_api_probe_fallback_category_timeout(self):
        from run_executor import _api_probe_fallback_category

        self.assertEqual(_api_probe_fallback_category({"ok": False, "error": "api_probe_timeout"}), "PROBE_TIMEOUT")

    def test_api_probe_fallback_category_rc(self):
        from run_executor import _api_probe_fallback_category

        self.assertEqual(_api_probe_fallback_category({"ok": False, "error": "api_probe_failed_rc_2"}), "PROBE_RC")

    def test_api_probe_fallback_category_invalid_json(self):
        from run_executor import _api_probe_fallback_category

        self.assertEqual(_api_probe_fallback_category({"ok": False, "error": "api_probe_invalid_json"}), "PROBE_INVALID_JSON")

    def test_normalize_api_probe_parses_json_on_nonzero_rc(self):
        from run_executor import _normalize_api_probe_from_subprocess

        stdout = '{"kind":"BINANCE_PRIVATE_PROBE","ok":false,"results":[{"probe":"positions","ok":false,"class":{"category":"AUTH","hint":"x"}}]}'
        obj = _normalize_api_probe_from_subprocess(stdout, 2, 8.0)
        self.assertEqual(obj.get("kind"), "BINANCE_PRIVATE_PROBE")
        self.assertEqual(obj.get("returncode"), 2)
        self.assertEqual(obj.get("timeout_sec"), 8.0)
        cats = []
        for r in (obj.get("results", []) or []):
            if isinstance(r, dict):
                cls = r.get("class", {}) if isinstance(r.get("class", {}), dict) else {}
                cats.append(str(cls.get("category", "")))
        self.assertIn("AUTH", cats)

    def test_write_ops_pause_records_reason(self):
        import json
        import tempfile
        from pathlib import Path

        from run_executor import _write_ops_pause

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            _write_ops_pause(str(out), True, reason="api_failed")
            state = json.loads((out / "ops_state.json").read_text(encoding="utf-8"))
            self.assertEqual(state.get("pause_entries"), True)
            self.assertEqual(state.get("reason"), "api_failed")
