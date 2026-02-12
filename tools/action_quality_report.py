import argparse
import json
import os
import time
from collections import Counter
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


def _iter_jsonl(path: Path):
    if not path.exists():
        return
    with path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            s = str(line).strip()
            if not s:
                continue
            try:
                obj = json.loads(s)
            except Exception:
                continue
            if isinstance(obj, dict):
                yield obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--plan-result", default="")
    ap.add_argument("--events", default="")
    args = ap.parse_args()

    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    out_root = Path(output_dir)
    plan_result_path = Path(args.plan_result) if str(args.plan_result or "").strip() else (out_root / "execute_plan_result.json")
    events_path = Path(args.events) if str(args.events or "").strip() else (out_root / "executor_events.jsonl")

    plan_obj = _load_json(plan_result_path) or {}
    results = plan_obj.get("results", []) if isinstance(plan_obj.get("results", []), list) else []
    run_id = str(plan_obj.get("run_id", "") or "")
    plan_hash = str(plan_obj.get("plan_hash", "") or "")

    timed_out_by_cid: dict[str, bool] = {}
    if run_id:
        for ev in _iter_jsonl(events_path):
            if str(ev.get("kind", "") or "") != "ORDER_FINAL_STATE":
                continue
            if str(ev.get("run_id", "") or "") != run_id:
                continue
            cid = str(ev.get("clientOrderId", "") or "")
            if not cid:
                continue
            timed_out_by_cid[cid] = bool(ev.get("timed_out", False))

    action_counter: Counter[str] = Counter()
    final_state_counter: Counter[str] = Counter()

    actions_total = 0
    orders_sent = 0
    order_ok = 0
    orders_with_final = 0
    filled = 0
    cancels = 0
    timeouts = 0
    maker_trades = 0
    taker_trades = 0
    adverse_slips: list[float] = []

    for r in results:
        if not isinstance(r, dict):
            continue
        actions_total += 1
        act = str(r.get("action", "") or "").upper() or "UNKNOWN"
        action_counter[act] += 1

        cid = str(r.get("clientOrderId", "") or "")
        if cid:
            orders_sent += 1
            if bool(r.get("order_ok", False)):
                order_ok += 1
        if cid and timed_out_by_cid.get(cid, False):
            timeouts += 1

        of = r.get("order_final", {}) if isinstance(r.get("order_final", {}), dict) else {}
        st = str(of.get("status", "") or "").upper()
        if st:
            orders_with_final += 1
            final_state_counter[st] += 1
            if st == "FILLED":
                filled += 1
            elif st in {"CANCELED", "EXPIRED", "REJECTED"}:
                cancels += 1

        mt = int(_to_float(of.get("maker_trade_count", 0.0), 0.0))
        tt = int(_to_float(of.get("taker_trade_count", 0.0), 0.0))
        maker_trades += mt if mt > 0 else 0
        taker_trades += tt if tt > 0 else 0

        mark = _to_float(r.get("mark_price", 0.0), 0.0)
        avg = _to_float(of.get("avgPrice", 0.0), 0.0)
        side = str((r.get("order", {}) or {}).get("side", "") or "").upper() if isinstance(r.get("order", {}), dict) else ""
        if mark > 0 and avg > 0 and side in {"BUY", "SELL"}:
            if side == "BUY":
                slip = max(0.0, (avg - mark) / mark * 10000.0)
            else:
                slip = max(0.0, (mark - avg) / mark * 10000.0)
            adverse_slips.append(float(slip))

    fill_rate = float(filled) / float(orders_with_final) if orders_with_final > 0 else 0.0
    cancel_rate = float(cancels) / float(orders_with_final) if orders_with_final > 0 else 0.0
    timeout_rate = float(timeouts) / float(orders_sent) if orders_sent > 0 else 0.0
    ok_rate = float(order_ok) / float(orders_sent) if orders_sent > 0 else 0.0
    maker_ratio = float(maker_trades) / float(maker_trades + taker_trades) if (maker_trades + taker_trades) > 0 else 0.0
    mean_slip = float(sum(adverse_slips) / len(adverse_slips)) if adverse_slips else 0.0

    out = {
        "ts_ms": _utc_ms(),
        "output_dir": str(output_dir).replace("\\", "/"),
        "run_id": run_id,
        "plan_hash": plan_hash,
        "counts": {
            "actions_total": actions_total,
            "orders_sent": orders_sent,
            "order_ok": order_ok,
            "orders_with_final": orders_with_final,
            "filled": filled,
            "cancels": cancels,
            "timeouts": timeouts,
        },
        "rates": {
            "order_ok_rate": ok_rate,
            "fill_rate_on_final": fill_rate,
            "cancel_rate_on_final": cancel_rate,
            "timeout_order_rate": timeout_rate,
        },
        "maker_fill": {"maker_trades": maker_trades, "taker_trades": taker_trades, "maker_ratio": maker_ratio},
        "adverse_slippage_bps": {
            "count": len(adverse_slips),
            "mean": mean_slip,
            "p50": _percentile(adverse_slips, 50),
            "p90": _percentile(adverse_slips, 90),
            "max": max(adverse_slips) if adverse_slips else 0.0,
        },
        "by_action": dict(action_counter),
        "by_final_status": dict(final_state_counter),
        "source": {
            "plan_result": str(plan_result_path).replace("\\", "/"),
            "events": str(events_path).replace("\\", "/"),
        },
    }

    out_root.mkdir(parents=True, exist_ok=True)
    p = out_root / "action_quality_report.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {p.as_posix()}")


if __name__ == "__main__":
    main()

