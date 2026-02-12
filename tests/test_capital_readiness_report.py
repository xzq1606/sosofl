import json
import tempfile
import unittest
from pathlib import Path


class TestCapitalReadinessReport(unittest.TestCase):
    def test_filters_forced_only_reduce(self):
        from tools.capital_readiness_report import _risk_real_only_reduce

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            now_ms = 1700000000000
            (root / "risk_events.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"ts_ms": now_ms, "new_mode": "ONLY_REDUCE", "reason": "connectivity_failed:FORCED"}),
                        json.dumps({"ts_ms": now_ms + 1, "new_mode": "ONLY_REDUCE", "reason": "api_fetch_failed:NETWORK_TIMEOUT"}),
                        json.dumps({"ts_ms": now_ms + 2, "new_mode": "HALT", "reason": "time_skew"}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            rep = _risk_real_only_reduce(root, window_hours=999999, ignore_substrings=["FORCED"], ignore_exact=[])
            self.assertEqual(int(rep["only_reduce_events_raw"]), 2)
            self.assertEqual(int(rep["only_reduce_events_ignored"]), 1)
            self.assertEqual(int(rep["only_reduce_events"]), 1)
            self.assertEqual(int(rep["halt_events"]), 1)

    def test_blocks_when_redlines_fail(self):
        from tools.capital_readiness_report import build_report

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "soak_summary.json").write_text(json.dumps({"status": "PASS"}, ensure_ascii=False), encoding="utf-8")
            (root / "weekly_profit_review.json").write_text(json.dumps({}), encoding="utf-8")
            (root / "pnl_snapshots.jsonl").write_text(json.dumps({"ts_ms": 1, "account": {"total_unrealized_pnl": 0.0}}) + "\n", encoding="utf-8")
            (root / "live_pnl_daily.csv").write_text("date,net_income\n2026-01-01,0\n" * 12, encoding="utf-8")
            (root / "exec_quality_redline_report.json").write_text(json.dumps({"ts_ms": int(1e12), "ok": False}, ensure_ascii=False), encoding="utf-8")
            (root / "cost_deviation_redline_report.json").write_text(json.dumps({"ts_ms": int(1e12), "ok": True}, ensure_ascii=False), encoding="utf-8")
            cfg = root / "cfg.json"
            cfg.write_text(
                json.dumps(
                    {
                        "window_hours": 999999,
                        "gate_runs_lookback": 0,
                        "gate_ok_rate_min": 0.0,
                        "require_soak_pass": False,
                        "max_real_only_reduce_events": 999,
                        "max_halt_events": 999,
                        "unrealized_stop_abs": 1e9,
                        "min_pnl_days_for_small": 0,
                        "min_sum_net_income_for_small": -1e9,
                        "redlines": {"enabled": True, "allow_missing": False, "require_exec_quality_ok": True, "require_cost_deviation_ok": True, "max_age_sec": 999999999},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rep = build_report(str(root), str(cfg))
            self.assertEqual(rep.get("decision"), "BLOCK")
            self.assertIn("redline_exec_quality_no_go", rep.get("reasons", []))

    def test_testnet_dependency_only_reduce_not_counted_as_internal(self):
        from tools.capital_readiness_report import build_report

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            now_ms = 1700000000000
            (root / "decision_bundle.json").write_text(json.dumps({"stage": "TESTNET"}, ensure_ascii=False), encoding="utf-8")
            (root / "soak_summary.json").write_text(json.dumps({"status": "PASS"}, ensure_ascii=False), encoding="utf-8")
            (root / "weekly_profit_review.json").write_text(json.dumps({}), encoding="utf-8")
            (root / "pnl_snapshots.jsonl").write_text(json.dumps({"ts_ms": now_ms, "account": {"total_unrealized_pnl": 0.0}}) + "\n", encoding="utf-8")
            (root / "live_pnl_daily.csv").write_text("date,net_income\n2026-01-01,0\n", encoding="utf-8")
            (root / "risk_events.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"ts_ms": now_ms, "new_mode": "ONLY_REDUCE", "reason": "ops_pause:connectivity_failed"}),
                        json.dumps({"ts_ms": now_ms + 1, "new_mode": "ONLY_REDUCE", "reason": "api_fetch_failed:PROBE_TIMEOUT"}),
                        json.dumps({"ts_ms": now_ms + 2, "new_mode": "ONLY_REDUCE", "reason": "ops_pause:execute_plan_stop_qty_too_small:BTCUSDT"}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (root / "acceptance_runs" / "r0").mkdir(parents=True, exist_ok=True)
            (root / "acceptance_runs" / "r0" / "production_gate_report.json").write_text(
                json.dumps({"ts_ms": now_ms, "ok": True, "profile": "rollout_300_canary", "failed": []}, ensure_ascii=False),
                encoding="utf-8",
            )
            cfg = root / "cfg.json"
            cfg.write_text(
                json.dumps(
                    {
                        "window_hours": 999999,
                        "gate_runs_lookback": 1,
                        "gate_ok_rate_min": 0.0,
                        "require_soak_pass": False,
                        "max_halt_events": 0,
                        "unrealized_stop_abs": 1e9,
                        "min_pnl_days_for_small": 0,
                        "min_sum_net_income_for_small": -1e9,
                        "redlines": {"enabled": False},
                        "stage_overrides": {
                            "TESTNET": {
                                "internal_only_reduce_events_cap": 5,
                                "dependency_only_reduce_reason_substrings": ["CONNECTIVITY_FAILED", "API_FETCH_FAILED:PROBE_TIMEOUT"],
                            }
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rep = build_report(str(root), str(cfg))
            self.assertTrue(bool(rep.get("ok")))
            self.assertEqual(int(rep.get("risk", {}).get("dependency_only_reduce_events", -1)), 2)
            self.assertEqual(int(rep.get("risk", {}).get("internal_only_reduce_events", -1)), 1)

    def test_reason_bucketization_for_binance_error_tuple(self):
        from tools.capital_readiness_report import build_report

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            now_ms = 1700000000000
            (root / "decision_bundle.json").write_text(json.dumps({"stage": "TESTNET"}, ensure_ascii=False), encoding="utf-8")
            (root / "soak_summary.json").write_text(json.dumps({"status": "PASS"}, ensure_ascii=False), encoding="utf-8")
            (root / "weekly_profit_review.json").write_text(json.dumps({}), encoding="utf-8")
            (root / "pnl_snapshots.jsonl").write_text(json.dumps({"ts_ms": now_ms, "account": {"total_unrealized_pnl": 0.0}}) + "\n", encoding="utf-8")
            (root / "live_pnl_daily.csv").write_text("date,net_income\n2026-01-01,0\n", encoding="utf-8")
            reason = "ops_pause:execute_plan_missing_stop:DOGEUSDT:(400, -4006, 'Stop price less than zero.', {'Content-Type': 'application/json'}, None)"
            (root / "risk_events.jsonl").write_text(json.dumps({"ts_ms": now_ms, "new_mode": "ONLY_REDUCE", "reason": reason}) + "\n", encoding="utf-8")
            (root / "acceptance_runs" / "r0").mkdir(parents=True, exist_ok=True)
            (root / "acceptance_runs" / "r0" / "production_gate_report.json").write_text(
                json.dumps({"ts_ms": now_ms, "ok": True, "profile": "rollout_300_canary", "failed": []}, ensure_ascii=False),
                encoding="utf-8",
            )
            cfg = root / "cfg.json"
            cfg.write_text(
                json.dumps(
                    {
                        "window_hours": 999999,
                        "gate_runs_lookback": 1,
                        "gate_ok_rate_min": 0.0,
                        "require_soak_pass": False,
                        "internal_only_reduce_events_cap": 99,
                        "max_halt_events": 0,
                        "unrealized_stop_abs": 1e9,
                        "min_pnl_days_for_small": 0,
                        "min_sum_net_income_for_small": -1e9,
                        "redlines": {"enabled": False},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rep = build_report(str(root), str(cfg))
            b = rep.get("risk", {}).get("top_reasons_bucketed", {})
            self.assertIn("ops_pause:execute_plan_missing_stop:DOGEUSDT:BINANCE(-4006):Stop price less than zero.", b)
            self.assertEqual(rep.get("risk", {}).get("internal_only_reduce_last_ts_ms", None), now_ms)
