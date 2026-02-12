import json
import tempfile
import time
import unittest
from pathlib import Path


class TestPhaseEPipelineController(unittest.TestCase):
    def test_tail_risk_apply_enforces_pause_entries_even_if_not_enforced(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now_ms = int(time.time() * 1000)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": now_ms, "pause_entries": False}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "execute_plan_result.json").write_text(json.dumps({"ts_ms": now_ms, "dry_run": False}, ensure_ascii=False), encoding="utf-8")

            def fake_tail_risk_gate_main():
                (out / "tail_risk_gate_report.json").write_text(
                    json.dumps({"ts_ms": now_ms, "ok": False, "tier": "NO_GO", "reasons": ["x"]}, ensure_ascii=False),
                    encoding="utf-8",
                )
                return 2

            old_mods = {}
            for k, v in {"tools.tail_risk_gate": types.SimpleNamespace(main=fake_tail_risk_gate_main)}.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {"require_health_fresh": True, "max_health_age_sec": 900, "require_execution_plan_present": True},
                    "refresh": {"enabled": False, "publish": False},
                    "gates": {"alpha_canary": {"enabled": False}, "tail_risk": {"enabled": True, "cfg": "x", "write_report": True, "enforce": False}},
                    "hard_gates": {"reconciliation": {"enabled": False}, "only_reduce": {"enabled": False}},
                    "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=True)
                self.assertTrue(bool(rep.get("ok", False)))
                st = json.loads((out / "ops_state.json").read_text(encoding="utf-8"))
                self.assertEqual(st.get("pause_entries"), True)
                self.assertEqual(str(st.get("reason", "")), "tail_risk_high")
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_no_apply_writes_reports_only(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")
            (out / "acceptance_state.json").write_text(json.dumps({"current_run_id": "run_1"}), encoding="utf-8")
            gate_dir = out / "acceptance_runs" / "run_1"
            gate_dir.mkdir(parents=True, exist_ok=True)
            (gate_dir / "production_gate_report.json").write_text(json.dumps({"ok": True, "ts_ms": 123, "profile": "rollout_300"}), encoding="utf-8")

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True, "plan": {"top1_weight": 0.4, "hhi": 0.2}}, ensure_ascii=False), encoding="utf-8")
                return 0

            def fake_upgrade_main():
                return 0

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
                "tools.phase_e_auto_upgrade": types.SimpleNamespace(main=fake_upgrade_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {"alpha_canary": {"enabled": True, "cfg": "x", "write_report": True}},
                    "actions": {"pause_entries_on_no_go": True, "write_alert_on_no_go": True},
                    "upgrade": {"enabled": True, "required_consecutive": 8, "max_age_sec": 100, "require_capital_readiness_decisions": ["ALLOW_TINY", "ALLOW_SMALL"]},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
                self.assertTrue(bool(rep.get("ok", False)))
                self.assertEqual((rep.get("production_gate_last") or {}).get("run_id"), "run_1")
                self.assertTrue(str((rep.get("refs") or {}).get("production_gate_report", "")).endswith("/acceptance_runs/run_1/production_gate_report.json"))
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_reconciliation_no_go_adds_action_and_signal(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")
            (out / "reconciliation_report.jsonl").write_text(
                json.dumps({"ts_ms": 123, "ok": False, "severity": "FAIL", "diffs": ["open_orders_unreadable"]}, ensure_ascii=False)
                + "\n",
                encoding="utf-8",
            )

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {"alpha_canary": {"enabled": True, "cfg": "x", "write_report": True}},
                    "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
                self.assertFalse(bool(rep.get("ok", True)))
                actions = list(rep.get("suggested_actions") or [])
                self.assertTrue(any(isinstance(a, dict) and a.get("action") == "FIX_RECONCILIATION" for a in actions))
                bundle = ctl.build_decision_bundle(rep)
                recon = (bundle.get("signals") or {}).get("reconciliation")
                self.assertTrue(isinstance(recon, dict))
                self.assertEqual(recon.get("ok"), False)
                self.assertEqual(recon.get("category"), "BINANCE_PRIVATE_PROBE_UNREADABLE")
                self.assertTrue(isinstance(recon.get("blockers"), list))
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_only_reduce_and_health_signals_in_bundle(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now_ms = int(time.time() * 1000)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": now_ms, "pause_entries": True}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")
            (out / "risk_events.jsonl").write_text(
                json.dumps({"ts_ms": now_ms, "new_mode": "ONLY_REDUCE", "reason": "api_fetch_failed"}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {"require_health_fresh": True, "max_health_age_sec": 900, "require_execution_plan_present": True},
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {"alpha_canary": {"enabled": True, "cfg": "x", "write_report": True}},
                    "hard_gates": {"only_reduce": {"enabled": True, "window_hours": 24}},
                    "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
                bundle = ctl.build_decision_bundle(rep)
                sig = bundle.get("signals") or {}

                health = sig.get("health")
                self.assertTrue(isinstance(health, dict))
                self.assertEqual(health.get("category"), "PAUSED")

                only_reduce = sig.get("only_reduce")
                self.assertTrue(isinstance(only_reduce, dict))
                self.assertEqual(only_reduce.get("category"), "TRIGGERED_RECENTLY")

                actions = list(rep.get("suggested_actions") or [])
                self.assertTrue(any(isinstance(a, dict) and a.get("action") == "ENFORCE_ONLY_REDUCE" for a in actions))
                self.assertFalse(any(isinstance(a, dict) and a.get("action") == "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO" for a in actions))
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_only_reduce_auto_clear_dependency_recovery(self):
        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now_ms = int(time.time() * 1000)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": now_ms, "pause_entries": False}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")
            (out / "risk_events.jsonl").write_text(
                json.dumps({"ts_ms": now_ms - 5000, "new_mode": "ONLY_REDUCE", "reason": "ops_pause:api_failed"}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            (out / "ops_state.json").write_text(
                json.dumps({"pause_entries": False, "ts_ms": now_ms - 2000, "last_reason": "auto_clear:api_failed"}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            (out / "alerts.jsonl").write_text(
                json.dumps({"ts_ms": now_ms - 1500, "kind": "ops_pause_auto_cleared", "reason": "api_failed"}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

            policy = {
                "precheck": {"require_health_fresh": True, "max_health_age_sec": 900, "require_execution_plan_present": True},
                "refresh": {"enabled": False},
                "gates": {},
                "hard_gates": {
                    "only_reduce": {"enabled": True, "window_hours": 24, "auto_clear_dependency": {"enabled": True, "min_age_sec": 0, "reasons": ["api_failed"]}}
                },
                "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
                "upgrade": {"enabled": False},
            }
            rep = ctl.build_pipeline_report(out, policy, apply=False)
            bundle = ctl.build_decision_bundle(rep)
            only_reduce = ((bundle.get("signals") or {}).get("only_reduce") or {})
            self.assertEqual(only_reduce.get("category"), "RECOVERED_AUTO_CLEAR")

    def test_only_reduce_not_enforced_does_not_block(self):
        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now_ms = int(time.time() * 1000)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": now_ms, "pause_entries": False}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")
            (out / "risk_events.jsonl").write_text(
                json.dumps({"ts_ms": now_ms - 5000, "new_mode": "ONLY_REDUCE", "reason": "ops_pause:api_failed"}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            policy = {
                "precheck": {"require_health_fresh": True, "max_health_age_sec": 900, "require_execution_plan_present": True},
                "refresh": {"enabled": False},
                "gates": {},
                "hard_gates": {"only_reduce": {"enabled": True, "window_hours": 24, "enforce": False}},
                "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
                "upgrade": {"enabled": False},
            }
            rep = ctl.build_pipeline_report(out, policy, apply=False)
            bundle = ctl.build_decision_bundle(rep)
            reasons = rep.get("reasons") or []
            self.assertFalse(any(str(x or "").strip() == "only_reduce_no_go" for x in reasons))
            actions = rep.get("suggested_actions") or []
            self.assertFalse(any(isinstance(a, dict) and a.get("action") == "ENFORCE_ONLY_REDUCE" for a in actions))
            sig = (bundle.get("signals") or {}).get("only_reduce") or {}
            self.assertEqual(sig.get("category"), "TRIGGERED_RECENTLY_SOFT")
            self.assertEqual(sig.get("ok"), True)

    def test_execute_plan_dry_run_signal_and_action(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now_ms = int(time.time() * 1000)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": now_ms, "pause_entries": False}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "execute_plan_result.json").write_text(json.dumps({"ts_ms": now_ms, "dry_run": True}, ensure_ascii=False), encoding="utf-8")

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {"require_health_fresh": True, "max_health_age_sec": 900, "require_execution_plan_present": True, "max_execute_plan_age_sec": 3600},
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {"alpha_canary": {"enabled": True, "cfg": "x", "write_report": True}},
                    "hard_gates": {"only_reduce": {"enabled": False}},
                    "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
                bundle = ctl.build_decision_bundle(rep)
                sig = bundle.get("signals") or {}

                self.assertEqual(bundle.get("schema_version"), 2)
                self.assertEqual(bundle.get("signals_version"), 3)
                self.assertEqual(bundle.get("actions_version"), 1)

                exe = sig.get("execute_plan")
                self.assertTrue(isinstance(exe, dict))
                self.assertEqual(exe.get("category"), "DRY_RUN")

                actions = list(rep.get("suggested_actions") or [])
                self.assertTrue(any(isinstance(a, dict) and a.get("action") == "CONFIRM_EXECUTION_PLAN" for a in actions))
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_execute_plan_missing_but_dry_run_file_present(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now_ms = int(time.time() * 1000)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": now_ms, "pause_entries": False}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "execute_plan_result_dry_run.json").write_text(json.dumps({"ts_ms": now_ms, "dry_run": True}, ensure_ascii=False), encoding="utf-8")

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {
                        "require_health_fresh": True,
                        "max_health_age_sec": 900,
                        "require_execution_plan_present": True,
                        "max_execute_plan_age_sec": 3600,
                    },
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {"alpha_canary": {"enabled": True, "cfg": "x", "write_report": True}},
                    "hard_gates": {"only_reduce": {"enabled": False}, "reconciliation": {"enabled": False}},
                    "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
                bundle = ctl.build_decision_bundle(rep)
                exe = (bundle.get("signals") or {}).get("execute_plan")
                self.assertTrue(isinstance(exe, dict))
                self.assertEqual(exe.get("category"), "MISSING")
                self.assertEqual(exe.get("dry_run_file_present"), True)
                blockers = exe.get("blockers") or []
                self.assertTrue("dry_run_result_present" in blockers)
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_exec_quality_and_cost_deviation_signals(self):
        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "error_budget_report.json").write_text(json.dumps({"ts_ms": int(time.time() * 1000), "freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            policy = {
                "precheck": {"require_health_fresh": False, "require_execution_plan_present": False, "require_execute_plan_confirmed": False},
                "refresh": {"enabled": False},
                "hard_gates": {"reconciliation": {"enabled": False}, "only_reduce": {"enabled": False}},
                "gates": {
                    "alpha_canary": {"enabled": False},
                    "exec_quality_redline": {"enabled": True, "enforce": False, "cfg": "configs/exec_quality_redline_policy_live.json"},
                    "cost_deviation_redline": {"enabled": True, "enforce": False, "cfg": "configs/cost_deviation_redline_policy_live.json"},
                },
                "upgrade": {"enabled": False},
                "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
            }
            rep = ctl.build_pipeline_report(out, policy, apply=False)
            bundle = ctl.build_decision_bundle(rep)
            sig = bundle.get("signals") or {}

            execq = sig.get("exec_quality")
            self.assertTrue(isinstance(execq, dict))
            self.assertIn(execq.get("category"), {"LOW_SAMPLE", "REGRESSION", "OK"})
            self.assertTrue(execq.get("cap_age_sec") is not None)
            self.assertTrue(execq.get("age_sec") is not None)

            cost = sig.get("cost_deviation")
            self.assertTrue(isinstance(cost, dict))
            self.assertIn(cost.get("category"), {"LOW_SAMPLE", "REGRESSION", "OK"})
            self.assertTrue(cost.get("cap_age_sec") is not None)
            self.assertTrue(cost.get("age_sec") is not None)

            eb = sig.get("error_budget")
            self.assertTrue(isinstance(eb, dict))
            self.assertEqual(eb.get("category"), "OK")
            self.assertTrue(eb.get("cap_age_sec") is not None)

            acts = list(bundle.get("suggested_actions") or [])
            self.assertTrue(any(isinstance(a, dict) and a.get("action") == "HOLD_UPGRADE" for a in acts))

    def test_squeeze_risk_signal_from_pump_fade_gate(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "error_budget_report.json").write_text(json.dumps({"ts_ms": int(time.time() * 1000), "freeze_change": False}, ensure_ascii=False), encoding="utf-8")

            def fake_pf_main():
                (out / "pump_fade_gate_report.json").write_text(
                    json.dumps({"ts_ms": int(time.time() * 1000), "ok": False, "tier": "NO_GO", "reasons": ["funding_pay_rate=0.003"]}, ensure_ascii=False),
                    encoding="utf-8",
                )
                return 2

            old = sys.modules.get("tools.pump_fade_gate")
            sys.modules["tools.pump_fade_gate"] = types.SimpleNamespace(main=fake_pf_main)
            try:
                policy = {
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": False, "require_execute_plan_confirmed": False},
                    "refresh": {"enabled": False},
                    "hard_gates": {"reconciliation": {"enabled": False}, "only_reduce": {"enabled": False}},
                    "gates": {"alpha_canary": {"enabled": False}, "pump_fade": {"enabled": True, "write_report": True}},
                    "upgrade": {"enabled": False},
                    "actions": {"pause_entries_on_no_go": False, "write_alert_on_no_go": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
                bundle = ctl.build_decision_bundle(rep)
                sig = bundle.get("signals") or {}
                sr = sig.get("squeeze_risk")
                self.assertTrue(isinstance(sr, dict))
                self.assertEqual(sr.get("category"), "HIGH_RISK")
                acts = list(bundle.get("suggested_actions") or [])
                self.assertTrue(any(isinstance(a, dict) and a.get("action") == "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO" for a in acts))
            finally:
                if old is None:
                    sys.modules.pop("tools.pump_fade_gate", None)
                else:
                    sys.modules["tools.pump_fade_gate"] = old

    def test_apply_no_go_sets_pause_entries(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": True}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": False, "reasons": ["x"]}, ensure_ascii=False), encoding="utf-8")
                return 2

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {"alpha_canary": {"enabled": True, "cfg": "x", "write_report": True}},
                    "actions": {"pause_entries_on_no_go": True, "write_alert_on_no_go": True, "apply_rollback": False},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=True)
                self.assertFalse(bool(rep.get("ok", True)))
                ops = json.loads((out / "ops_state.json").read_text(encoding="utf-8"))
                self.assertTrue(bool(ops.get("pause_entries", False)))
                self.assertEqual(str(ops.get("reason", "") or ""), "phase_e_pipeline_no_go")
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_upgrade_blocked_by_capital_readiness(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": False, "decision": "ALLOW_TINY"}, ensure_ascii=False), encoding="utf-8")

            called = {"upgrade": 0}

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            def fake_upgrade_main():
                called["upgrade"] += 1
                return 0

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
                "tools.phase_e_auto_upgrade": types.SimpleNamespace(main=fake_upgrade_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {"alpha_canary": {"enabled": True, "cfg": "x", "write_report": True}},
                    "actions": {"apply_upgrade": True},
                    "upgrade": {"enabled": True, "require_capital_readiness_decisions": ["ALLOW_TINY", "ALLOW_SMALL"]},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=True)
                self.assertFalse(bool(rep.get("ok", True)))
                self.assertEqual(called["upgrade"], 0)
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_profitability_gate_blocks_pipeline(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999, "pause_entries": False, "policy_hash": "x"}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            def fake_profit_main():
                (out / "m14_profitability_report.json").write_text(json.dumps({"ok": False}, ensure_ascii=False), encoding="utf-8")
                return 2

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
                "tools.m14_profitability_check": types.SimpleNamespace(main=fake_profit_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {
                        "alpha_canary": {"enabled": True, "cfg": "x", "write_report": True},
                        "profitability": {"enabled": True, "cfg": "configs/m14_acceptance.json", "enforce": True},
                    },
                    "actions": {"apply_upgrade": False},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
                self.assertFalse(bool(rep.get("ok", True)))
                self.assertIn("profitability_no_go", list(rep.get("reasons", [])))
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_stage_override_changes_refresh_cfg(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")
            (out / "pipeline_state.json").write_text(json.dumps({"stage": "RESEARCH"}, ensure_ascii=False), encoding="utf-8")

            got = {"screening_cfg": None}

            def fake_refresh_main():
                argv = list(sys.argv)
                if "--screening-cfg" in argv:
                    got["screening_cfg"] = argv[argv.index("--screening-cfg") + 1]
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "default_stage": "LIVE",
                    "stages": {"RESEARCH": {"refresh": {"screening_cfg": "configs/strategy_screening_policy_research.json", "publish": False}}},
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
                    "refresh": {"enabled": True, "screening_cfg": "configs/strategy_screening_policy_live.json", "publish": True},
                    "gates": {"alpha_canary": {"enabled": True, "cfg": "x", "write_report": True}},
                    "actions": {},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
                self.assertEqual(str(rep.get("stage")), "RESEARCH")
                self.assertEqual(got["screening_cfg"], "configs/strategy_screening_policy_research.json")
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_stage_override_changes_alpha_canary_cfg_and_disables_upgrade(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")
            (out / "pipeline_state.json").write_text(json.dumps({"stage": "RESEARCH"}, ensure_ascii=False), encoding="utf-8")

            got = {"alpha_cfg": None, "upgrade_called": 0}

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                argv = list(sys.argv)
                if "--cfg" in argv:
                    got["alpha_cfg"] = argv[argv.index("--cfg") + 1]
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            def fake_upgrade_main():
                got["upgrade_called"] += 1
                return 0

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
                "tools.phase_e_auto_upgrade": types.SimpleNamespace(main=fake_upgrade_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "default_stage": "LIVE",
                    "stages": {
                        "RESEARCH": {
                            "gates": {"alpha_canary": {"cfg": "configs/alpha_canary_gate_policy_research.json"}},
                            "upgrade": {"enabled": False},
                        }
                    },
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {"alpha_canary": {"enabled": True, "cfg": "configs/alpha_canary_gate_policy_live.json", "write_report": True}},
                    "actions": {"apply_upgrade": True},
                    "upgrade": {"enabled": True, "require_capital_readiness_decisions": ["ALLOW_TINY", "ALLOW_SMALL"]},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=True)
                self.assertEqual(str(rep.get("stage")), "RESEARCH")
                self.assertEqual(got["alpha_cfg"], "configs/alpha_canary_gate_policy_research.json")
                self.assertEqual(got["upgrade_called"], 0)
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_research_stage_does_not_pause_entries(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": True}, ensure_ascii=False), encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")
            (out / "pipeline_state.json").write_text(json.dumps({"stage": "RESEARCH"}, ensure_ascii=False), encoding="utf-8")

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": False, "reasons": ["x"]}, ensure_ascii=False), encoding="utf-8")
                return 2

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "default_stage": "LIVE",
                    "stages": {"RESEARCH": {"actions": {"pause_entries_on_no_go": False}}},
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {"alpha_canary": {"enabled": True, "cfg": "x", "write_report": True}},
                    "actions": {"pause_entries_on_no_go": True},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=True)
                self.assertFalse(bool(rep.get("ok", True)))
                self.assertFalse(bool((out / "ops_state.json").exists()))
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_execq_and_cost_redline_can_block_pipeline(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False}, ensure_ascii=False), encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL"}, ensure_ascii=False), encoding="utf-8")

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            def fake_execq_main():
                (out / "exec_quality_redline_report.json").write_text(json.dumps({"ok": False}, ensure_ascii=False), encoding="utf-8")
                return 2

            def fake_cost_main():
                (out / "cost_deviation_redline_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
                "tools.exec_quality_redline_report": types.SimpleNamespace(main=fake_execq_main),
                "tools.cost_deviation_redline_report": types.SimpleNamespace(main=fake_cost_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {
                        "alpha_canary": {"enabled": True, "cfg": "x", "write_report": True},
                        "exec_quality_redline": {"enabled": True, "cfg": "x"},
                        "cost_deviation_redline": {"enabled": True, "cfg": "x"},
                    },
                    "actions": {},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
                self.assertFalse(bool(rep.get("ok", True)))
                self.assertIn("exec_quality_redline_no_go", rep.get("reasons", []))
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old

    def test_contracts_can_block_pipeline(self):
        import sys
        import types

        import tools.phase_e_pipeline_controller as ctl

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "healthcheck.json").write_text(json.dumps({"ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "execution_plan_latest.txt").write_text("20260101", encoding="utf-8")
            (out / "error_budget_report.json").write_text(json.dumps({"freeze_change": False, "budget_ok": True}, ensure_ascii=False), encoding="utf-8")
            (out / "capital_readiness_report.json").write_text(json.dumps({"ok": True, "decision": "ALLOW_SMALL", "ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "exec_quality_redline_report.json").write_text(json.dumps({"ok": True, "ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")
            (out / "cost_deviation_redline_report.json").write_text(json.dumps({"ok": True, "ts_ms": 9999999999999}, ensure_ascii=False), encoding="utf-8")

            def fake_refresh_main():
                return 0

            def fake_alpha_gate_main():
                (out / "alpha_canary_gate_report.json").write_text(json.dumps({"ok": True}, ensure_ascii=False), encoding="utf-8")
                return 0

            def fake_contracts_main():
                (out / "artifact_contracts_report.json").write_text(json.dumps({"ts_ms": 1, "ok": False, "failed": [{"name": "x"}]}, ensure_ascii=False), encoding="utf-8")
                return 0

            old_mods = {}
            for k, v in {
                "tools.phase_e_strategy_refresh": types.SimpleNamespace(main=fake_refresh_main),
                "tools.alpha_canary_gate": types.SimpleNamespace(main=fake_alpha_gate_main),
                "tools.artifact_contracts_check": types.SimpleNamespace(main=fake_contracts_main),
            }.items():
                old_mods[k] = sys.modules.get(k)
                sys.modules[k] = v

            try:
                policy = {
                    "precheck": {"require_health_fresh": False, "require_execution_plan_present": True},
                    "refresh": {"enabled": True, "publish": False},
                    "gates": {"alpha_canary": {"enabled": True, "cfg": "x", "write_report": True}},
                    "contracts": {"enabled": True, "cfg": "x", "min_alert_interval_sec": 0},
                    "guardrails": {"enabled": False},
                    "actions": {},
                    "upgrade": {"enabled": False},
                }
                rep = ctl.build_pipeline_report(out, policy, apply=False)
                self.assertFalse(bool(rep.get("ok", True)))
                self.assertIn("artifact_contracts_no_go", rep.get("reasons", []))
            finally:
                for k, old in old_mods.items():
                    if old is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = old
