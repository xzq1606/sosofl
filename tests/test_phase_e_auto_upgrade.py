import json
import os
import sys
import tempfile
import unittest
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class TestPhaseEAutoUpgrade(unittest.TestCase):
    def test_min_soak_env_zero_does_not_lower_default(self):
        import tools.phase_e_auto_upgrade as au

        os.environ["PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC"] = "0"
        try:
            meta = au._min_soak_meta("rollout_5k")
        finally:
            os.environ.pop("PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC", None)
        self.assertEqual(int(meta.get("min_soak_sec_default")), 24 * 3600)
        self.assertEqual(int(meta.get("min_soak_sec")), 24 * 3600)
        self.assertFalse(bool(meta.get("min_soak_allow_lower")))

    def test_consecutive_ok_respects_max_age(self):
        import tools.phase_e_auto_upgrade as au

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            base = out / "acceptance_runs"
            now_ms = au._now_ms()
            for i in range(8):
                run = base / f"20260130_00000{i}_x"
                _write_json(
                    run / "production_gate_report.json",
                    {
                        "ts_ms": now_ms - (10_000 * i),
                        "ok": True,
                        "profile": "rollout_2k",
                        "failed": [],
                        "steps": [
                            {"name": "m21_official_alignment_gate", "ok": True},
                            {"name": "m22_short_only_invariant_gate", "ok": True},
                        ],
                    },
                )
            cnt, oldest, newest = au._consecutive_ok_profile_meta(out, "rollout_2k", max_age_sec=3600)
            self.assertEqual(cnt, 8)
            self.assertIsNotNone(oldest)
            self.assertIsNotNone(newest)

            cnt2, _, _ = au._consecutive_ok_profile_meta(out, "rollout_2k", max_age_sec=1)
            self.assertEqual(cnt2, 0)

    def test_consecutive_ok_requires_steps(self):
        import tools.phase_e_auto_upgrade as au

        env0 = dict(os.environ)
        try:
            os.environ["PHASEE_AUTO_UPGRADE_REQUIRE_GATE_STEPS"] = "m21_official_alignment_gate,m22_short_only_invariant_gate"
            with tempfile.TemporaryDirectory() as d:
                out = Path(d)
                base = out / "acceptance_runs"
                now_ms = au._now_ms()
                for i in range(8):
                    run = base / f"20260130_00010{i}_x"
                    _write_json(
                        run / "production_gate_report.json",
                        {"ts_ms": now_ms - (10_000 * i), "ok": True, "profile": "rollout_2k", "failed": [], "steps": [{"name": "m21_official_alignment_gate", "ok": True}]},
                    )
                cnt, _, _ = au._consecutive_ok_profile_meta(out, "rollout_2k", max_age_sec=3600)
                self.assertEqual(cnt, 0)
        finally:
            os.environ.clear()
            os.environ.update(env0)

    def test_allowed_upgrade_chain(self):
        import tools.phase_e_auto_upgrade as au

        self.assertEqual(au.ALLOWED_UPGRADES.get("rollout_2k"), "rollout_5k")
        self.assertEqual(au.ALLOWED_UPGRADES.get("rollout_5k"), "rollout_15k")
        self.assertEqual(au.ALLOWED_UPGRADES.get("rollout_15k"), "rollout_25k")
        self.assertIsNone(au.ALLOWED_UPGRADES.get("rollout_25k"))
        self.assertIn("rollout_25k", au.LEVEL_TARGETS)

    def test_state_appends_history(self):
        import tools.phase_e_auto_upgrade as au

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            os.environ["OUTPUT_DIR"] = str(out)
            os.environ["PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC"] = "0"
            os.environ["PHASEE_AUTO_UPGRADE_ALLOW_MIN_SOAK_LOWER"] = "1"
            os.environ["PHASEE_AUTO_UPGRADE_MIN_PNL_DAYS"] = "0"
            os.environ["PHASEE_AUTO_UPGRADE_MIN_SUM_NET_INCOME"] = "0"

            state_path = out / "phase_e_auto_upgrade_state.json"
            _write_json(
                state_path,
                {
                    "ts_ms": 1,
                    "status": "PASS",
                    "note": "upgraded",
                    "current_profile": "rollout_2k",
                    "next_profile": "rollout_5k",
                    "required_consecutive": 8,
                    "consecutive_ok": 8,
                    "oldest_gate_ts_ms": 1,
                    "newest_gate_ts_ms": 2,
                    "max_age_sec": 10800,
                },
            )

            base = out / "acceptance_runs"
            now_ms = au._now_ms()
            for i in range(8):
                run = base / f"20260130_01000{i}_x"
                _write_json(
                    run / "production_gate_report.json",
                    {
                        "ts_ms": now_ms - (10_000 * i),
                        "ok": True,
                        "profile": "rollout_5k",
                        "failed": [],
                        "steps": [
                            {"name": "m21_official_alignment_gate", "ok": True},
                            {"name": "m22_short_only_invariant_gate", "ok": True},
                        ],
                    },
                )
            (out / "exec_quality_redline_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True}, ensure_ascii=False), encoding="utf-8")
            (out / "cost_deviation_redline_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True}, ensure_ascii=False), encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ts_ms": now_ms, "decision": "ALLOW_SMALL", "ok": True}, ensure_ascii=False), encoding="utf-8")
            (out / "pipeline_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True, "reasons": []}, ensure_ascii=False), encoding="utf-8")
            (out / "m14_profitability_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True, "status": "PASS", "reasons": []}, ensure_ascii=False), encoding="utf-8")
            (out / "execute_plan_result.json").write_text(
                json.dumps({"ts_ms": now_ms, "dry_run": False, "plan_path": str(out / "execution_plan_20260130.csv"), "run_id": "x"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (out / "m16_phase_e_upgrade_report.json").write_text(
                json.dumps({"ts_ms": now_ms, "ok": True, "reasons": [], "date": "20260130", "profile": "rollout_5k"}, ensure_ascii=False),
                encoding="utf-8",
            )

            env_path = out / "env.phase_e"
            env_path.write_text("", encoding="utf-8")
            gate_override = out / "override.conf"
            gate_override.write_text("", encoding="utf-8")

            argv0 = sys.argv[:]
            try:
                sys.argv = [
                    "phase_e_auto_upgrade.py",
                    "--current-profile",
                    "rollout_5k",
                    "--env-path",
                    str(env_path),
                    "--gate-override-path",
                    str(gate_override),
                    "--dry-run",
                ]
                rc = au.main()
            finally:
                sys.argv = argv0
                os.environ.pop("PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC", None)
                os.environ.pop("PHASEE_AUTO_UPGRADE_ALLOW_MIN_SOAK_LOWER", None)
                os.environ.pop("PHASEE_AUTO_UPGRADE_MIN_PNL_DAYS", None)
                os.environ.pop("PHASEE_AUTO_UPGRADE_MIN_SUM_NET_INCOME", None)

            self.assertEqual(rc, 0)
            st = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st.get("schema"), 2)
            self.assertIsInstance(st.get("history"), list)
            self.assertGreaterEqual(len(st.get("history")), 2)
            self.assertEqual(st.get("last", {}).get("note"), "dry_run_would_upgrade")

    def test_state_migrates_schema_without_upgrade(self):
        import tools.phase_e_auto_upgrade as au

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            os.environ["OUTPUT_DIR"] = str(out)

            state_path = out / "phase_e_auto_upgrade_state.json"
            _write_json(
                state_path,
                {"ts_ms": 1, "status": "PASS", "note": "upgraded", "current_profile": "rollout_2k", "next_profile": "rollout_5k"},
            )

            env_path = out / "env.phase_e"
            env_path.write_text("", encoding="utf-8")
            gate_override = out / "override.conf"
            gate_override.write_text("", encoding="utf-8")

            argv0 = sys.argv[:]
            try:
                sys.argv = [
                    "phase_e_auto_upgrade.py",
                    "--current-profile",
                    "rollout_5k",
                    "--env-path",
                    str(env_path),
                    "--gate-override-path",
                    str(gate_override),
                    "--dry-run",
                ]
                rc = au.main()
            finally:
                sys.argv = argv0

            self.assertEqual(rc, 0)
            st = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st.get("schema"), 2)

    def test_min_soak_blocks_upgrade(self):
        import tools.phase_e_auto_upgrade as au

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            os.environ["OUTPUT_DIR"] = str(out)
            os.environ["PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC"] = "999999"

            base = out / "acceptance_runs"
            now_ms = au._now_ms()
            for i in range(8):
                run = base / f"20260130_02000{i}_x"
                _write_json(
                    run / "production_gate_report.json",
                    {
                        "ts_ms": now_ms - (10_000 * i),
                        "ok": True,
                        "profile": "rollout_5k",
                        "failed": [],
                        "steps": [
                            {"name": "m21_official_alignment_gate", "ok": True},
                            {"name": "m22_short_only_invariant_gate", "ok": True},
                        ],
                    },
                )

            env_path = out / "env.phase_e"
            env_path.write_text("", encoding="utf-8")
            gate_override = out / "override.conf"
            gate_override.write_text("", encoding="utf-8")

            argv0 = sys.argv[:]
            try:
                sys.argv = [
                    "phase_e_auto_upgrade.py",
                    "--current-profile",
                    "rollout_5k",
                    "--env-path",
                    str(env_path),
                    "--gate-override-path",
                    str(gate_override),
                    "--dry-run",
                ]
                rc = au.main()
            finally:
                sys.argv = argv0
                os.environ.pop("PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC", None)

            self.assertEqual(rc, 0)
            state_path = out / "phase_e_auto_upgrade_state.json"
            st = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st.get("last", {}).get("note"), "blocked_min_soak")

    def test_profitability_blocks_upgrade(self):
        import tools.phase_e_auto_upgrade as au

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            os.environ["OUTPUT_DIR"] = str(out)
            os.environ["PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC"] = "0"
            os.environ["PHASEE_AUTO_UPGRADE_ALLOW_MIN_SOAK_LOWER"] = "1"
            os.environ["PHASEE_AUTO_UPGRADE_MIN_PNL_DAYS"] = "3"
            os.environ["PHASEE_AUTO_UPGRADE_MIN_SUM_NET_INCOME"] = "0"

            (out / "live_pnl_daily.csv").write_text(
                "date,net_income\n2026-01-29,-1\n2026-01-30,-1\n2026-01-31,-1\n",
                encoding="utf-8",
            )

            base = out / "acceptance_runs"
            now_ms = au._now_ms()
            for i in range(8):
                run = base / f"20260130_03000{i}_x"
                _write_json(
                    run / "production_gate_report.json",
                    {
                        "ts_ms": now_ms - (10_000 * i),
                        "ok": True,
                        "profile": "rollout_5k",
                        "failed": [],
                        "steps": [
                            {"name": "m21_official_alignment_gate", "ok": True},
                            {"name": "m22_short_only_invariant_gate", "ok": True},
                        ],
                    },
                )
            (out / "exec_quality_redline_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True}, ensure_ascii=False), encoding="utf-8")
            (out / "cost_deviation_redline_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True}, ensure_ascii=False), encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ts_ms": now_ms, "decision": "ALLOW_SMALL", "ok": True}, ensure_ascii=False), encoding="utf-8")
            (out / "pipeline_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True, "reasons": []}, ensure_ascii=False), encoding="utf-8")
            (out / "m14_profitability_report.json").write_text(json.dumps({"ts_ms": now_ms, "ok": True, "status": "PASS", "reasons": []}, ensure_ascii=False), encoding="utf-8")
            (out / "execute_plan_result.json").write_text(
                json.dumps({"ts_ms": now_ms, "dry_run": False, "plan_path": str(out / "execution_plan_20260130.csv"), "run_id": "x"}, ensure_ascii=False),
                encoding="utf-8",
            )
            (out / "m16_phase_e_upgrade_report.json").write_text(
                json.dumps({"ts_ms": now_ms, "ok": True, "reasons": [], "date": "20260130", "profile": "rollout_5k"}, ensure_ascii=False),
                encoding="utf-8",
            )

            env_path = out / "env.phase_e"
            env_path.write_text("", encoding="utf-8")
            gate_override = out / "override.conf"
            gate_override.write_text("", encoding="utf-8")

            argv0 = sys.argv[:]
            try:
                sys.argv = [
                    "phase_e_auto_upgrade.py",
                    "--current-profile",
                    "rollout_5k",
                    "--env-path",
                    str(env_path),
                    "--gate-override-path",
                    str(gate_override),
                    "--dry-run",
                ]
                rc = au.main()
            finally:
                sys.argv = argv0
                os.environ.pop("PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC", None)
                os.environ.pop("PHASEE_AUTO_UPGRADE_ALLOW_MIN_SOAK_LOWER", None)
                os.environ.pop("PHASEE_AUTO_UPGRADE_MIN_PNL_DAYS", None)
                os.environ.pop("PHASEE_AUTO_UPGRADE_MIN_SUM_NET_INCOME", None)

            self.assertEqual(rc, 0)
            state_path = out / "phase_e_auto_upgrade_state.json"
            st = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(st.get("last", {}).get("note"), "blocked_profitability")
