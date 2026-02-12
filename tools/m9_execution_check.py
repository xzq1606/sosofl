import argparse
import json
import os
import time
from pathlib import Path


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _tail_jsonl(path: Path, max_bytes: int = 200000) -> list[dict]:
    if not path.exists():
        return []
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            start = max(0, size - max_bytes)
            f.seek(start, 0)
            data = f.read()
    except Exception:
        return []
    try:
        text = data.decode("utf-8", errors="ignore")
    except Exception:
        return []
    out = []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _norm_symbol(sym: str) -> str:
    return "".join(ch for ch in (sym or "").upper() if ch.isalnum())


def _pick_latest_by_ts_or_mtime(paths: list[Path]) -> tuple[Path | None, dict | None]:
    best_p: Path | None = None
    best_obj: dict | None = None
    best_ts: int | None = None
    for p in paths:
        obj = _read_json(p)
        if not isinstance(obj, dict) or not obj:
            obj = None
        ts = None
        if obj is not None:
            try:
                ts = int(obj.get("ts_ms", None)) if obj.get("ts_ms", None) is not None else None
            except Exception:
                ts = None
        if ts is None:
            try:
                ts = int(p.stat().st_mtime * 1000)
            except Exception:
                ts = None
        if ts is None:
            continue
        if best_ts is None or ts >= best_ts:
            best_ts = ts
            best_p = p
            best_obj = obj
    return best_p, best_obj


def _apply_from_execute_plan_result(out_root: Path) -> dict | None:
    p_live = out_root / "execute_plan_result.json"
    obj_live = _read_json(p_live)
    if isinstance(obj_live, dict) and obj_live:
        try:
            ts_ms = int(obj_live.get("ts_ms", None)) if obj_live.get("ts_ms", None) is not None else int(p_live.stat().st_mtime * 1000)
        except Exception:
            ts_ms = None
        if ts_ms is not None:
            return {
                "ts_ms": ts_ms,
                "plan_hash": str(obj_live.get("plan_hash", "") or ""),
                "dry_run": bool(obj_live.get("dry_run", True)),
                "testnet": bool(obj_live.get("testnet", False)),
                "actions": int(obj_live.get("actions", 0) or 0),
                "cancels": int(obj_live.get("cancels", 0) or 0),
                "_source": p_live.name,
            }

    p_dry = out_root / "execute_plan_result_dry_run.json"
    obj_dry = _read_json(p_dry)
    if not isinstance(obj_dry, dict) or not obj_dry:
        return None
    try:
        ts_ms = int(obj_dry.get("ts_ms", None)) if obj_dry.get("ts_ms", None) is not None else int(p_dry.stat().st_mtime * 1000)
    except Exception:
        return None
    return {
        "ts_ms": ts_ms,
        "plan_hash": str(obj_dry.get("plan_hash", "") or ""),
        "dry_run": bool(obj_dry.get("dry_run", True)),
        "testnet": bool(obj_dry.get("testnet", False)),
        "actions": int(obj_dry.get("actions", 0) or 0),
        "cancels": int(obj_dry.get("cancels", 0) or 0),
        "_source": p_dry.name,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--max-age-sec", type=float, default=600)
    ap.add_argument("--require-apply", action="store_true")
    ap.add_argument("--require-no-order-errors", action="store_true")
    ap.add_argument("--require-stops", action="store_true")
    ap.add_argument("--require-achievement", action="store_true")
    ap.add_argument("--max-achievement-bps", type=float, default=300.0)
    args = ap.parse_args()

    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    out_root = Path(output_dir)
    oms = _read_json(out_root / "oms_state.json") or {}
    apply_obj = oms.get("execution_plan_apply", {}) if isinstance(oms.get("execution_plan_apply", {}), dict) else {}
    if not apply_obj:
        apply_obj = _apply_from_execute_plan_result(out_root) or {}
        if args.require_apply:
            raise SystemExit("M9_EXECUTION NO-GO: missing execution_plan_apply in oms_state.json")
        print("M9_EXECUTION SKIP: no execution_plan_apply")
        return

    now_ms = int(time.time() * 1000)
    apply_ts = int(apply_obj.get("ts_ms", 0) or 0)
    age_ms = now_ms - apply_ts if apply_ts > 0 else 10**18
    cap_ms = int(float(args.max_age_sec) * 1000)
    if age_ms > cap_ms:
        raise SystemExit(f"M9_EXECUTION NO-GO: apply too old age_ms={age_ms} cap_ms={cap_ms}")

    plan_hash = str(apply_obj.get("plan_hash", "") or "")
    actions = int(apply_obj.get("actions", 0) or 0)
    cancels = int(apply_obj.get("cancels", 0) or 0)
    dry_run = bool(apply_obj.get("dry_run", True))
    testnet = bool(apply_obj.get("testnet", False))
    mode = str((oms.get("mode", "") or "")).upper()
    live_like = mode in {"LIVE", "PROD", "PRODUCTION", "TESTNET_LIVE", "LIVE_TESTNET"}
    if live_like and (not dry_run) and (not testnet):
        raise SystemExit("M9_EXECUTION NO-GO: live execution must be testnet")

    events = _tail_jsonl(out_root / "executor_events.jsonl", max_bytes=300000)
    window_start_ms = max(0, apply_ts - 120000)
    window_end_ms = now_ms + 120000
    order_errors = []
    stop_events = {}
    for e in events:
        ts = int(e.get("ts_ms", 0) or 0)
        if ts < window_start_ms or ts > window_end_ms:
            continue
        kind = str(e.get("kind", "")).upper()
        if kind == "ORDER_ERROR":
            order_errors.append(e)
        if kind in {"STOP_SENT", "STOP_PRESENT"}:
            sym = _norm_symbol(str(e.get("symbol", "") or ""))
            if sym:
                stop_events[sym] = kind

    if args.require_no_order_errors and order_errors:
        raise SystemExit(f"M9_EXECUTION NO-GO: ORDER_ERROR count={len(order_errors)}")

    if args.require_achievement and live_like and (not dry_run):
        ach = apply_obj.get("achievements", [])
        if not isinstance(ach, list) or not ach:
            raise SystemExit("M9_EXECUTION NO-GO: missing achievements in oms_state.execution_plan_apply")
        too_far = []
        for a in ach:
            if not isinstance(a, dict):
                continue
            sym = _norm_symbol(str(a.get("symbol", "") or ""))
            try:
                bps = float(a.get("diff_bps", 0.0) or 0.0)
            except Exception:
                bps = 0.0
            if bps > float(args.max_achievement_bps):
                too_far.append({"symbol": sym, "diff_bps": bps})
        if too_far:
            raise SystemExit(
                f"M9_EXECUTION NO-GO: achievement too far max_bps={args.max_achievement_bps} offenders={too_far}"
            )

    missing_stops = []
    if args.require_stops and live_like and (not dry_run):
        plan = oms.get("execution_plan", {}) if isinstance(oms.get("execution_plan", {}), dict) else {}
        symbols = plan.get("symbols_active", []) if isinstance(plan.get("symbols_active", []), list) else []
        for s in symbols:
            sym = _norm_symbol(str(s or "").strip())
            if not sym:
                continue
            if sym not in stop_events:
                missing_stops.append(sym)
        if missing_stops:
            raise SystemExit(f"M9_EXECUTION NO-GO: missing stop evidence for symbols={missing_stops}")

    print(
        json.dumps(
            {
                "status": "PASS",
                "output_dir": str(output_dir).replace("\\", "/"),
                "apply_age_ms": age_ms,
                "plan_hash": plan_hash,
                "dry_run": dry_run,
                "testnet": testnet,
                "actions": actions,
                "cancels": cancels,
                "order_error_count": len(order_errors),
                "stop_evidence_count": len(stop_events),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
