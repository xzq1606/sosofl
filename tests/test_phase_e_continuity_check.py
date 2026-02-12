import json
import tempfile
import unittest
from pathlib import Path


class TestPhaseEContinuityCheck(unittest.TestCase):
    def test_missing_files_reports_no_go(self):
        import tools.phase_e_continuity_check as cc

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            cfg = out / "contracts.json"
            cfg.write_text(json.dumps({"version": 1, "contracts": []}, ensure_ascii=False), encoding="utf-8")
            rep = cc.build_continuity_report(
                out,
                window_minutes=60,
                contracts_cfg=str(cfg),
                max_gate_age_sec=3600,
                max_events_age_sec=900,
            )
            self.assertFalse(bool(rep.get("ok", True)))
            codes = {str(i.get("code")) for i in (rep.get("issues") or []) if isinstance(i, dict)}
            self.assertIn("missing_decision_bundle", codes)
            self.assertIn("missing_production_gate_report", codes)
            self.assertIn("missing_executor_events", codes)

    def test_ok_when_core_artifacts_present(self):
        import tools.phase_e_continuity_check as cc

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now_ms = 9999999999999
            (out / "healthcheck.json").write_text(
                json.dumps({"ts_ms": now_ms, "pause_entries": False, "policy_hash": "x"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (out / "decision_bundle.json").write_text(
                json.dumps(
                    {
                        "ts_ms": now_ms,
                        "decision": "GO",
                        "action": "CONTINUE",
                        "reasons": [],
                        "refs": {},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (out / "acceptance_state.json").write_text(json.dumps({"current_run_id": "run_1"}), encoding="utf-8")
            gate_dir = out / "acceptance_runs" / "run_1"
            gate_dir.mkdir(parents=True, exist_ok=True)
            (gate_dir / "production_gate_report.json").write_text(
                json.dumps({"ok": True, "ts_ms": now_ms, "profile": "rollout_300"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (out / "executor_events.jsonl").write_text(json.dumps({"ts_ms": now_ms, "kind": "ORDER_SUBMIT"}) + "\n", encoding="utf-8")

            cfg = out / "contracts.json"
            cfg.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "contracts": [
                            {"name": "healthcheck", "path": "healthcheck.json", "max_age_sec": 999999, "ts_field": "ts_ms", "required_fields": ["pause_entries", "policy_hash"]},
                            {"name": "decision_bundle", "path": "decision_bundle.json", "max_age_sec": 999999, "ts_field": "ts_ms", "required_fields": ["decision", "action", "reasons", "refs"]},
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            rep = cc.build_continuity_report(
                out,
                window_minutes=60,
                contracts_cfg=str(cfg),
                max_gate_age_sec=999999,
                max_events_age_sec=999999,
            )
            self.assertTrue(bool(rep.get("ok", False)))

