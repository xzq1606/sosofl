import argparse
import json
import os
import time
from pathlib import Path


def _read_json(path: Path):
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default


def _latest_trade_notional(output_dir: Path) -> float | None:
    p = output_dir / "execute_plan_result.json"
    obj = _read_json(p)
    if not isinstance(obj, dict):
        return None
    results = obj.get("results", []) if isinstance(obj.get("results", []), list) else []
    total = 0.0
    any_ = False
    for r in results:
        if not isinstance(r, dict):
            continue
        of = r.get("order_final", {}) if isinstance(r.get("order_final", {}), dict) else {}
        cq = of.get("cumQuote", None)
        if cq is None:
            continue
        v = _to_float(cq, 0.0)
        if v <= 0:
            continue
        total += v
        any_ = True
    return float(total) if any_ else None


def _slippage_from_exec_quality(output_dir: Path) -> dict | None:
    p = output_dir / "m5_exec_quality_report.json"
    obj = _read_json(p)
    if not isinstance(obj, dict):
        return None
    slip = obj.get("adverse_slippage_bps", {}) if isinstance(obj.get("adverse_slippage_bps", {}), dict) else {}
    return {"mean": slip.get("mean", None), "p90": slip.get("p90", None), "fills": (obj.get("counts", {}) or {}).get("fills", None)}

def _append_jsonl(path: Path, obj: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    except Exception:
        pass

def write_cost_deviation_report(output_dir: str, date: str = "today") -> Path:
    out_root = Path(str(output_dir)).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    date_ymd = str(date).strip()
    if date_ymd.lower() in {"today", "utc_today"}:
        date_ymd = time.strftime("%Y-%m-%d", time.gmtime(time.time()))

    attr = _read_json(out_root / "daily_attribution.json")
    totals = (attr or {}).get("totals", {}) if isinstance((attr or {}).get("totals", {}), dict) else {}
    fees = _to_float(totals.get("fees", 0.0), 0.0)

    notional = _latest_trade_notional(out_root)
    observed_fee_bps = None
    if notional and notional > 0:
        observed_fee_bps = float((-fees) / float(notional) * 10000.0)

    expected_fee_bps = _to_float(os.environ.get("EXPECTED_TAKER_FEE_BPS", "4.0"), 4.0)
    fee_dev = (observed_fee_bps - expected_fee_bps) if observed_fee_bps is not None else None

    slip = _slippage_from_exec_quality(out_root)
    expected_slip_mean = _to_float(os.environ.get("EXPECTED_ADVERSE_SLIPPAGE_BPS_MEAN", "2.0"), 2.0)
    slip_dev = None
    if slip and slip.get("mean") is not None:
        slip_dev = _to_float(slip.get("mean"), 0.0) - expected_slip_mean

    report = {
        "ok": True,
        "ts_ms": int(time.time() * 1000),
        "output_dir": str(output_dir).replace("\\", "/"),
        "date": date_ymd,
        "date_ymd": date_ymd,
        "inputs": {
            "fees_usdt": fees,
            "trade_notional_usdt": notional,
            "m5_exec_quality": slip,
        },
        "observed": {"fee_bps": observed_fee_bps, "adverse_slippage_bps_mean": (slip or {}).get("mean", None), "adverse_slippage_bps_p90": (slip or {}).get("p90", None)},
        "expected": {"fee_bps": expected_fee_bps, "adverse_slippage_bps_mean": expected_slip_mean},
        "deviation": {"fee_bps": fee_dev, "adverse_slippage_bps_mean": slip_dev},
    }

    out_path = out_root / "cost_deviation_report.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _append_jsonl(out_root / "cost_deviation_events.jsonl", report)
    return out_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default=os.environ.get("OUTPUT_DIR", "reports"))
    ap.add_argument("--date", default="today")
    args = ap.parse_args()
    p = write_cost_deviation_report(str(args.output_dir), date=str(args.date))
    print(json.dumps({"ok": True, "path": str(p).replace("\\", "/")}, ensure_ascii=False))
