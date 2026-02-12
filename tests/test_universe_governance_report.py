import json
import sys
import tempfile
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))


def test_universe_governance_filters_by_eligibility_cost_and_funding():
    import tools.universe_governance_report as mod

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        wl = out / "universe.csv"
        wl.write_text("Symbol\nA/USDT\nB/USDT\nC/USDT\n", encoding="utf-8")
        cand = out / "pump_fade_canary.csv"
        cand.write_text(
            "\n".join(
                [
                    "symbol,edge_score,pump_fade_score,regime_risk_score,pump_ret,drawdown,funding_pay_rate,cost_bps_roundtrip,pump_fade_eligible,pump_fade_no_go_reason",
                    "A/USDT,50,10,10,0.1,0.1,0.00010,5,1,",
                    "B/USDT,60,10,10,0.1,0.1,0.00100,5,1,",
                    "C/USDT,70,10,10,0.1,0.1,0.00010,50,1,",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        cfg = out / "cfg.json"
        cfg.write_text(json.dumps({"max_positions": 10, "min_positions": 1, "max_cost_bps_roundtrip": 20.0, "max_abs_funding_pay_rate": 0.00025}, ensure_ascii=False), encoding="utf-8")
        rep = mod.build_report(output_dir=out, cfg_path=str(cfg), whitelist_csv=str(wl), candidates_csv=str(cand))
        assert rep.get("ok") is True
        assert rep.get("output", {}).get("selected") == 1
        assert rep.get("selected") == ["A/USDT"]


def test_universe_governance_blacklist_ttl_blocks_until_good_streak_releases():
    import tools.universe_governance_report as mod

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        wl = out / "universe.csv"
        wl.write_text("Symbol\nA/USDT\n", encoding="utf-8")
        cand = out / "pump_fade_canary.csv"
        cand.write_text(
            "\n".join(
                [
                    "symbol,edge_score,funding_pay_rate,cost_bps_roundtrip,pump_fade_eligible,pump_fade_no_go_reason",
                    "A/USDT,50,0.00001,1,1,",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        bl = out / "universe_governance_blacklist.json"
        bl.write_text(
            json.dumps(
                {
                    "schema": "universe_governance_blacklist_v1",
                    "entries": {
                        "A/USDT": {
                            "added_ts_ms": 1,
                            "last_ts_ms": 1,
                            "until_ts_ms": 9999999999999,
                            "reason": "funding_pay_rate_abs_too_high",
                            "good_streak": 1,
                        }
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        cfg = out / "cfg.json"
        cfg.write_text(
            json.dumps(
                {
                    "max_positions": 10,
                    "min_positions": 1,
                    "max_cost_bps_roundtrip": 20.0,
                    "max_abs_funding_pay_rate": 0.00025,
                    "blacklist_ttl": {
                        "enabled": True,
                        "state_file": str(bl),
                        "ttl_sec_default": 3600,
                        "ttl_sec_by_reason": {"funding_pay_rate_abs_too_high": 3600},
                        "reasons_to_blacklist": ["funding_pay_rate_abs_too_high"],
                        "release_good_streak": 2,
                        "max_entries": 50,
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        rep = mod.build_report(output_dir=out, cfg_path=str(cfg), whitelist_csv=str(wl), candidates_csv=str(cand))
        assert rep.get("selected") == ["A/USDT"]
        bl2 = json.loads(bl.read_text(encoding="utf-8"))
        assert "A/USDT" not in (bl2.get("entries") or {})
