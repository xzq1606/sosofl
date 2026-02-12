import argparse
import json
import os
import sys
from pathlib import Path


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/m12_acceptance.json")
    args = ap.parse_args()

    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    report = _load_json(Path(output_dir) / "m5_exec_quality_report.json")
    if not report:
        raise SystemExit(f"M12 NO-GO: missing m5_exec_quality_report.json in {output_dir}")

    cfg = _load_json(Path(args.cfg)) or {}
    th = cfg.get("thresholds", {}) if isinstance(cfg.get("thresholds", {}), dict) else {}

    counts = report.get("counts", {}) if isinstance(report.get("counts", {}), dict) else {}
    rates = report.get("rates", {}) if isinstance(report.get("rates", {}), dict) else {}
    slip = report.get("adverse_slippage_bps", {}) if isinstance(report.get("adverse_slippage_bps", {}), dict) else {}

    fills = int(counts.get("fills", report.get("fills_count", 0) or 0) or 0)
    cancel_rate = float(rates.get("cancel_rate", report.get("cancel_rate", 0.0) or 0.0) or 0.0)
    mean_slip = float(slip.get("mean", report.get("slippage_bps_mean", 0.0) or 0.0) or 0.0)
    p90_slip = float(slip.get("p90", report.get("slippage_bps_p90", 0.0) or 0.0) or 0.0)

    require_fills = bool(th.get("require_fills", False))
    if require_fills and fills <= 0:
        raise SystemExit("M12 NO-GO: require_fills but fills_count=0")

    cap_cancel = float(th.get("cancel_rate_cap", 1.0) or 1.0)
    if cancel_rate > cap_cancel:
        raise SystemExit(f"M12 NO-GO: cancel_rate={cancel_rate} cap={cap_cancel}")

    cap_mean = float(th.get("mean_slippage_bps_cap", 1e9) or 1e9)
    if mean_slip > cap_mean:
        raise SystemExit(f"M12 NO-GO: mean_slippage_bps={mean_slip} cap={cap_mean}")

    cap_p90 = float(th.get("p90_slippage_bps_cap", 1e9) or 1e9)
    if p90_slip > cap_p90:
        raise SystemExit(f"M12 NO-GO: p90_slippage_bps={p90_slip} cap={cap_p90}")

    print("M12_EXEC_QUALITY PASS")


if __name__ == "__main__":
    main()
