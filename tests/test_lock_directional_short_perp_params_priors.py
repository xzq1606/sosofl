import json
import os
import sys
import tempfile
from pathlib import Path


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def test_lock_params_includes_priors_when_provided():
    import tools.lock_directional_short_perp_params as lock

    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        screening = {"global_top": [{"fast": 10, "slow": 30, "min_spread_bps": 1.2, "symbols": 10, "score": 1.0}]}
        base_cfg = {"signal": {"fast_window": 24, "slow_window": 72, "min_spread_bps_for_entry": 0.0}}
        priors = {"short_open_leverage": {"p90": 20.0, "p95": 30.0}, "top_symbols_by_short_close_pnl": [{"symbol": "BTC-USDT-SWAP"}]}

        rep_path = out / "strategy_screening_report.json"
        base_path = out / "base.json"
        pri_path = out / "priors.json"
        _write_json(rep_path, screening)
        _write_json(base_path, base_cfg)
        _write_json(pri_path, priors)

        env0 = dict(os.environ)
        argv0 = sys.argv[:]
        try:
            os.environ["OUTPUT_DIR"] = str(out)
            sys.argv = [
                "lock.py",
                "--output-dir",
                str(out),
                "--screening-report",
                str(rep_path),
                "--priors-json",
                str(pri_path),
                "--base-cfg",
                str(base_path),
                "--out-cfg",
                str(out / "locked.json"),
            ]
            rc = lock.main()
        finally:
            sys.argv = argv0
            os.environ.clear()
            os.environ.update(env0)

        assert rc == 0
        locked = json.loads((out / "locked.json").read_text(encoding="utf-8"))
        lp = locked.get("locked_params", {})
        assert "priors_ref" in lp
        assert lp.get("priors", {}).get("short_open_leverage_p90") == 20.0
        assert lp.get("priors", {}).get("top_symbols_short_close_pnl") == ["BTC-USDT-SWAP"]

