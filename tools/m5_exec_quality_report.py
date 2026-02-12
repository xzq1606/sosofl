import argparse
import json
import os
import time
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default


def _percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    xs = sorted(vals)
    if len(xs) == 1:
        return float(xs[0])
    p = min(100.0, max(0.0, float(p)))
    k = (len(xs) - 1) * (p / 100.0)
    f = int(k)
    c = min(len(xs) - 1, f + 1)
    if f == c:
        return float(xs[f])
    d0 = xs[f] * (c - k)
    d1 = xs[c] * (k - f)
    return float(d0 + d1)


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
    ap.add_argument("--plan-result", default="")
    args = ap.parse_args()

    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    out_root = Path(output_dir)
    plan_result_path = Path(args.plan_result) if str(args.plan_result or "").strip() else (out_root / "execute_plan_result.json")

    plan_obj = _load_json(plan_result_path) or {}
    results = plan_obj.get("results", []) if isinstance(plan_obj.get("results", []), list) else []

    orders = 0
    fills = 0
    cancels = 0
    maker_trades = 0
    taker_trades = 0
    adverse_slips = []

    for r in results:
        if not isinstance(r, dict):
            continue
        if str(r.get("action", "") or "").upper() != "MARKET_ADJUST":
            continue
        of = r.get("order_final", {}) if isinstance(r.get("order_final", {}), dict) else {}
        st = str(of.get("status", "") or "").upper()
        if not st:
            continue
        orders += 1
        if st == "FILLED":
            fills += 1
        elif st in {"CANCELED", "EXPIRED", "REJECTED"}:
            cancels += 1
        mt = _to_float(of.get("maker_trade_count", 0.0), 0.0)
        tt = _to_float(of.get("taker_trade_count", 0.0), 0.0)
        maker_trades += int(mt) if mt > 0 else 0
        taker_trades += int(tt) if tt > 0 else 0
        mark = _to_float(r.get("mark_price", 0.0), 0.0)
        avg = _to_float(of.get("avgPrice", 0.0), 0.0)
        side = str((r.get("order", {}) or {}).get("side", "") or "").upper() if isinstance(r.get("order", {}), dict) else ""
        if mark > 0 and avg > 0 and side in {"BUY", "SELL"}:
            if side == "BUY":
                slip = max(0.0, (avg - mark) / mark * 10000.0)
            else:
                slip = max(0.0, (mark - avg) / mark * 10000.0)
            adverse_slips.append(float(slip))

    fill_rate = float(fills) / float(orders) if orders > 0 else 0.0
    cancel_rate = float(cancels) / float(orders) if orders > 0 else 0.0
    maker_ratio = float(maker_trades) / float(maker_trades + taker_trades) if (maker_trades + taker_trades) > 0 else 0.0

    mean_slip = float(sum(adverse_slips) / len(adverse_slips)) if adverse_slips else 0.0
    out = {
        "ts_ms": _utc_ms(),
        "output_dir": str(output_dir).replace("\\", "/"),
        "plan_hash": str(plan_obj.get("plan_hash", "") or ""),
        "counts": {"orders": orders, "fills": fills, "cancels": cancels},
        "rates": {"fill_rate": fill_rate, "cancel_rate": cancel_rate},
        "maker_fill": {"maker_trades": maker_trades, "taker_trades": taker_trades, "maker_ratio": maker_ratio},
        "adverse_slippage_bps": {
            "count": len(adverse_slips),
            "mean": mean_slip,
            "p50": _percentile(adverse_slips, 50),
            "p90": _percentile(adverse_slips, 90),
            "max": max(adverse_slips) if adverse_slips else 0.0,
        },
        "source": {"plan_result": str(plan_result_path).replace("\\", "/")},
    }

    out_root.mkdir(parents=True, exist_ok=True)
    p = out_root / "m5_exec_quality_report.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {p.as_posix()}")


if __name__ == "__main__":
    main()
