import json
import sys
import tempfile
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))


def test_cost_deviation_redline_aggregates_by_date_ymd():
    import tools.cost_deviation_redline_report as mod

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        evs = out / "cost_deviation_events.jsonl"
        evs.write_text(
            "\n".join(
                [
                    json.dumps({"ts_ms": 1, "date_ymd": "2026-01-01", "observed": {"fee_bps": 1.0, "adverse_slippage_bps_mean": 2.0}}, ensure_ascii=False),
                    json.dumps({"ts_ms": 2, "date_ymd": "2026-01-02", "observed": {"fee_bps": 1.0, "adverse_slippage_bps_mean": 2.0}}, ensure_ascii=False),
                    json.dumps({"ts_ms": 3, "date_ymd": "2026-01-03", "observed": {"fee_bps": 1.0, "adverse_slippage_bps_mean": 2.0}}, ensure_ascii=False),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        cfg = out / "cfg.json"
        cfg.write_text(json.dumps({"lookback_days": 14, "min_days": 2, "limits": {"total_cost_bps_p90_max": 10.0}}, ensure_ascii=False), encoding="utf-8")
        rep = mod.build_report(str(out), str(cfg))
        assert rep.get("ok") is True
        assert rep.get("stats", {}).get("days") == 3
