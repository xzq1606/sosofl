import argparse
import json
import os
from pathlib import Path


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default


def write_cost_assumptions(output_dir: str) -> Path:
    out_root = Path(str(output_dir)).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    fee_bps_add = _to_float(os.environ.get("COST_STRESS_FEE_BPS", "0"), 0.0)
    slippage_bps_add = _to_float(os.environ.get("COST_STRESS_SLIPPAGE_BPS", "0"), 0.0)

    obj = {
        "output_dir": str(output_dir).replace("\\", "/"),
        "assumptions": {
            "backtest_engine": {
                "maker_fill_ratio_static": 0.6,
                "base_maker_fill_ratio_dynamic": 0.8,
                "maker_slippage_bps": 0.5,
                "taker_slippage_bps": 2.0,
            },
            "stress": {"fee_bps_add": float(fee_bps_add), "slippage_bps_add": float(slippage_bps_add)},
            "live_expectations": {
                "expected_taker_fee_bps": _to_float(os.environ.get("EXPECTED_TAKER_FEE_BPS", "4.0"), 4.0),
                "expected_adverse_slippage_bps_mean": float(2.0 + slippage_bps_add),
            },
        },
    }

    out_path = out_root / "cost_assumptions.json"
    out_path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default=os.environ.get("OUTPUT_DIR", "reports"))
    args = ap.parse_args()
    p = write_cost_assumptions(str(args.output_dir))
    print(json.dumps({"ok": True, "path": str(p).replace("\\", "/")}, ensure_ascii=False))
