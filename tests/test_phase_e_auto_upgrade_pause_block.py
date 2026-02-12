import json
import os
import sys
import tempfile
import unittest
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class TestPhaseEAutoUpgradePauseBlock(unittest.TestCase):
    def test_blocks_when_pause_entries_true(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.phase_e_auto_upgrade as au

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "acceptance_runs").mkdir(parents=True, exist_ok=True)

            now = au._now_ms()
            for i in range(2):
                run_id = f"20260201_00000{i}_deadbeef"
                run_dir = out / "acceptance_runs" / run_id
                run_dir.mkdir(parents=True, exist_ok=True)
                _write_json(
                    run_dir / "production_gate_report.json",
                    {
                        "ts_ms": now - (60_000 * (2 - i)),
                        "ok": True,
                        "profile": "rollout_2k",
                        "failed": [],
                        "steps": [
                            {"name": "m21_official_alignment_gate", "ok": True},
                            {"name": "m22_short_only_invariant_gate", "ok": True},
                        ],
                    },
                )

            _write_json(out / "error_budget_report.json", {"ts_ms": now, "budget_ok": True, "freeze_change": False, "freeze_reasons": []})
            _write_json(out / "healthcheck.json", {"ts_ms": now, "mode": "LIVE", "pause_entries": True, "policy_hash": "x"})
            _write_json(out / "ops_state.json", {"ts_ms": now, "pause_entries": True})
            (out / "risk_events.jsonl").write_text("", encoding="utf-8")

            env_path = out / "env.phase_e"
            env_path.write_text("RISK_POLICY_PATH=configs/risk_policies/risk_policy_rollout_2k.json\nMAX_TOTAL_NOTIONAL=2000\n", encoding="utf-8")
            gate_override = out / "production_gate_profile_override.txt"
            gate_override.write_text("rollout_2k\n", encoding="utf-8")

            env0 = dict(os.environ)
            argv0 = sys.argv[:]
            try:
                os.environ["OUTPUT_DIR"] = str(out)
                os.environ["PHASEE_AUTO_UPGRADE_REQUIRE_CAPITAL_OK"] = "0"
                os.environ["PHASEE_AUTO_UPGRADE_REQUIRE_PIPELINE_OK"] = "0"
                os.environ["PHASEE_AUTO_UPGRADE_ALLOW_MIN_SOAK_LOWER"] = "1"
                os.environ["PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC"] = "0"
                sys.argv = [
                    "phase_e_auto_upgrade.py",
                    "--env-path",
                    str(env_path),
                    "--gate-override-path",
                    str(gate_override),
                    "--current-profile",
                    "rollout_2k",
                    "--required-consecutive",
                    "2",
                    "--max-age-sec",
                    "10800",
                ]
                rc = au.main()
            finally:
                sys.argv = argv0
                os.environ.clear()
                os.environ.update(env0)

            self.assertEqual(rc, 0)
            st_path = out / "phase_e_auto_upgrade_state.json"
            self.assertTrue(st_path.exists())
            st = json.loads(st_path.read_text(encoding="utf-8"))
            last = st.get("last", {})
            self.assertEqual(str(last.get("note")), "blocked_paused_or_only_reduce")
            self.assertTrue(bool(last.get("pause_entries")))

            self.assertEqual(gate_override.read_text(encoding="utf-8").strip(), "rollout_2k")
            self.assertIn("risk_policy_rollout_2k", env_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
