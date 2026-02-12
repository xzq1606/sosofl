import argparse
import json
import os
import time
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--min-ts-ms", type=int, default=0)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir).resolve()
    oms_path = out_root / "oms_state.json"
    if not oms_path.exists():
        raise SystemExit("M22_SHORT_ONLY NO-GO: missing oms_state.json")
    oms = _read_json(oms_path)
    apply_obj = oms.get("execution_plan_apply", {}) if isinstance(oms.get("execution_plan_apply", {}), dict) else {}
    if not apply_obj:
        raise SystemExit("M22_SHORT_ONLY NO-GO: missing execution_plan_apply in oms_state.json")

    if _is_yes(os.environ.get("SHORT_ONLY_ENFORCE", "")) and bool(apply_obj.get("dry_run", True)):
        raise SystemExit("M22_SHORT_ONLY NO-GO: dry_run=true while SHORT_ONLY_ENFORCE=1")

    min_ts_ms = int(args.min_ts_ms or 0)
    ts_ms = int(apply_obj.get("ts_ms", 0) or 0)
    if min_ts_ms > 0 and ts_ms > 0 and ts_ms < min_ts_ms:
        raise SystemExit("M22_SHORT_ONLY NO-GO: execution_plan_apply too old")

    tol = 0.0
    raw_tol = str(os.environ.get("SHORT_ONLY_LONG_TOL", "") or "").strip()
    if raw_tol:
        try:
            tol = float(raw_tol)
        except Exception:
            tol = 0.0
    tol = max(0.0, float(tol))

    violations: list[dict] = []
    achievements = apply_obj.get("achievements", []) if isinstance(apply_obj.get("achievements", []), list) else []
    for a in achievements:
        if not isinstance(a, dict):
            continue
        sym = str(a.get("symbol", "") or "").strip()
        try:
            post_amt = float(a.get("post_amt", 0.0) or 0.0)
        except Exception:
            post_amt = 0.0
        if post_amt > tol:
            violations.append({"symbol": sym, "post_amt": post_amt, "tol": tol})

    if violations:
        raise SystemExit(f"M22_SHORT_ONLY NO-GO: long_positions_detected={violations}")

    print(json.dumps({"ok": True, "ts_ms": _utc_ms(), "output_dir": out_root.as_posix(), "violations": []}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

