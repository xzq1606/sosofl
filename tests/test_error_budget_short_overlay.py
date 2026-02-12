import json
import sys
import tempfile
import time
import unittest
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


class TestErrorBudgetShortOverlay(unittest.TestCase):
    def test_unrealized_drawdown_triggers_freeze(self):
        sys.path.append(str(Path(__file__).resolve().parents[1]))
        import tools.error_budget_report as ebr

        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            now_ms = int(time.time() * 1000)

            pol = out / "risk_policy.json"
            _write_json(pol, {"limits": {"max_total_notional": 100.0}})
            _write_json(out / "healthcheck.json", {"policy_path": str(pol)})
            _write_json(out / "daily_status.json", {"attribution": {"funding": 0.0}})
            _write_json(out / "cost_deviation_report.json", {"observed": {"fee_bps": 1.0, "adverse_slippage_bps_p90": 1.0}})
            _append_jsonl(out / "live_pnl_snapshot.jsonl", {"ts_ms": now_ms, "account": {"total_notional": 100.0, "total_unrealized_pnl": -2.0}})

            cfg = out / "cfg.json"
            _write_json(
                cfg,
                {
                    "version": 2,
                    "window_hours": 1.0,
                    "burn_windows_hours": [1.0],
                    "gate_runs_lookback": 1,
                    "gate_ok_rate_min": 0.0,
                    "ignore_only_reduce_reason_substrings": [],
                    "ignore_only_reduce_reasons_exact": [],
                    "max_real_only_reduce_events": 999,
                    "max_halt_events": 999,
                    "exec": {"min_order_final_state_count": 0, "max_order_error_rate": 1.0, "max_timeout_order_rate": 1.0},
                    "redlines": {"enabled": False},
                    "short_overlay": {
                        "enabled": True,
                        "window_minutes": 60,
                        "max_unrealized_drawdown_bps": 120,
                        "max_funding_loss_bps_of_cap": 999,
                        "max_total_cost_bps_p90": 999,
                    },
                },
            )

            rep = ebr.build_report(str(out), cfg_path=str(cfg))
            self.assertTrue(rep.get("freeze_change"))
            self.assertTrue(any("short_overlay:unrealized_drawdown_bps" in str(x) for x in rep.get("freeze_reasons", [])))


if __name__ == "__main__":
    unittest.main()

