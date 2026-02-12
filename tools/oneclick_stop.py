from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _to_int(x) -> int | None:
    if x is None:
        return None
    try:
        return int(x)
    except Exception:
        return None


def _p(path: Path) -> str:
    try:
        return str(path.resolve()).replace("\\", "/")
    except Exception:
        return str(path).replace("\\", "/")


def _read_json(path: Path) -> dict | None:
    if not path.exists() or not path.is_file():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _read_jsonl_tail(path: Path, max_bytes: int = 512 * 1024) -> list[dict]:
    if not path.exists() or not path.is_file():
        return []
    try:
        size = int(path.stat().st_size or 0)
    except Exception:
        size = 0
    start = 0
    if size > max_bytes:
        start = max(0, size - max_bytes)
    try:
        with path.open("rb") as f:
            if start:
                f.seek(start)
            b = f.read(size - start if size > start else max_bytes)
    except Exception:
        return []
    try:
        text = b.decode("utf-8")
    except Exception:
        text = b.decode("utf-8", errors="replace")
    rows: list[dict] = []
    for ln in text.splitlines():
        s = (ln or "").strip()
        if not s:
            continue
        if s.startswith("\ufeff"):
            s = s.lstrip("\ufeff")
        try:
            obj = json.loads(s)
        except Exception:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def _pick_gate_report_path(output_dir: Path) -> str:
    st = _read_json(output_dir / "acceptance_state.json") or {}
    rid = str(st.get("current_run_id", "") or "").strip()
    if rid:
        return _p(output_dir / "acceptance_runs" / rid / "production_gate_report.json")
    return ""


def _fresh_enough(ts_ms: int | None, *, now_ms: int, window_ms: int) -> bool:
    if ts_ms is None or ts_ms <= 0:
        return False
    return (now_ms - int(ts_ms)) <= int(window_ms)


def _has_4120(e: dict) -> bool:
    try:
        s = json.dumps(e, ensure_ascii=False)
    except Exception:
        s = str(e)
    return "-4120" in s


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oneclick_stop")
    ap.add_argument("--output-dir", default="", help="覆盖 OUTPUT_DIR（默认读取环境变量）")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    ap.add_argument("--window-minutes", type=float, default=60.0)
    args = ap.parse_args(argv)

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    output_dir = Path(out)
    now_ms = _now_ms()
    window_ms = int(float(args.window_minutes) * 60 * 1000)

    decision_bundle_path = output_dir / "decision_bundle.json"
    decision_bundle = _read_json(decision_bundle_path) or {}
    decision_ts_ms = _to_int(decision_bundle.get("ts_ms", None))
    if decision_ts_ms is None and decision_bundle_path.exists():
        try:
            decision_ts_ms = int(decision_bundle_path.stat().st_mtime * 1000)
        except Exception:
            decision_ts_ms = None

    gate_report_path = _pick_gate_report_path(output_dir)

    from tools.phase_gate import _check_m9

    m9_ok, m9_detail = _check_m9(output_dir.resolve())

    events = _read_jsonl_tail(output_dir / "executor_events.jsonl")
    since_ms = now_ms - window_ms
    stop_incompat_hits: list[str] = []
    stop_fatal_hits: list[str] = []
    latest_incompat_ts = 0
    latest_stop_ok_ts = 0
    for e in events:
        ts = int(e.get("ts_ms", 0) or 0)
        if ts and ts < since_ms:
            continue
        kind = str(e.get("kind", "") or "").strip().upper()
        if kind in {"STOP_CONFIRM_FAILED", "STOP_RECREATED_FAILED"}:
            sym = str(e.get("symbol", "") or "").strip()
            stop_fatal_hits.append(f"{kind}:{sym}" if sym else kind)
        if kind in {"STOP_SENT", "STOP_CONFIRMED", "STOP_PRESENT"}:
            ok = bool(e.get("order_ok", True))
            if kind == "STOP_SENT":
                ok = bool(e.get("order_ok", False))
            if ok:
                latest_stop_ok_ts = max(latest_stop_ok_ts, ts or 0)
        if kind == "BINANCE_CALL_FAILED":
            cls = e.get("class", {}) if isinstance(e.get("class", {}), dict) else {}
            cat = str(cls.get("category", "") or "").strip().upper()
            if cat == "STOP_ORDER_INCOMPATIBLE" or _has_4120(e):
                stop_incompat_hits.append(cat or "STOP_ORDER_INCOMPATIBLE")
                latest_incompat_ts = max(latest_incompat_ts, ts or 0)
        if _has_4120(e):
            stop_incompat_hits.append("-4120")
            latest_incompat_ts = max(latest_incompat_ts, ts or 0)

    blockers: list[str] = []
    if not bool(m9_ok):
        blockers.append(f"m9_stop_coverage:{str(m9_detail)}")
    if stop_fatal_hits:
        blockers.append("stop_fatal:" + ",".join(sorted(set(stop_fatal_hits))[:12]))
    if stop_incompat_hits and not (latest_stop_ok_ts and latest_stop_ok_ts > latest_incompat_ts):
        blockers.append("stop_incompatible_or_-4120:" + ",".join(sorted(set(stop_incompat_hits))[:12]))

    ready = len(blockers) == 0
    status = "STOP_READY" if ready else "STOP_NOT_READY"

    evidence = {
        "conclude_path": _p(decision_bundle_path) if decision_bundle_path.exists() else "",
        "conclude_ts_ms": decision_ts_ms,
        "gate_report_path": gate_report_path,
    }
    payload = {
        "schema": "oneclick_stop_v1",
        "ts_ms": now_ms,
        "status": status,
        "ready": bool(ready),
        "blockers": blockers,
        "facts": {"m9_stop_coverage_ok": bool(m9_ok), "m9_detail": str(m9_detail)},
        "evidence": evidence,
    }

    if str(args.format) == "json":
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0 if ready else 2

    sys.stdout.write(f"{status} blockers={','.join(blockers) if blockers else 'none'}\n")
    sys.stdout.write(
        f"EVIDENCE conclude={evidence.get('conclude_path')} ts_ms={evidence.get('conclude_ts_ms')} gate_report={evidence.get('gate_report_path')}\n"
    )
    return 0 if ready else 2


if __name__ == "__main__":
    raise SystemExit(main())
