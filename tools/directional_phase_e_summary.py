from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _to_int(x, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return int(default)


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _only_reduce_ratio(output_dir: Path, lookback_hours: float) -> dict:
    p = output_dir / "risk_events.jsonl"
    if not p.exists():
        return {"ok": True, "ratio": 0.0, "reason": "missing_risk_events"}
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - int(float(lookback_hours) * 3600 * 1000)

    events = []
    last_before = None
    with p.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = (line or "").strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            ts = _to_int(obj.get("ts_ms", 0), 0)
            if ts <= 0:
                continue
            if ts < start_ms:
                if last_before is None or ts > _to_int(last_before.get("ts_ms", 0), 0):
                    last_before = obj
                continue
            if ts <= end_ms:
                events.append(obj)

    events.sort(key=lambda x: _to_int(x.get("ts_ms", 0), 0))
    mode = str((last_before or {}).get("new_mode", "NORMAL") or "NORMAL").upper()
    t_cur = start_ms
    only_ms = 0
    total_ms = max(1, end_ms - start_ms)
    for ev in events:
        t = _to_int(ev.get("ts_ms", 0), 0)
        if t <= t_cur:
            mode = str(ev.get("new_mode", mode) or mode).upper()
            continue
        dt = min(end_ms, t) - t_cur
        if mode == "ONLY_REDUCE":
            only_ms += dt
        t_cur = t
        mode = str(ev.get("new_mode", mode) or mode).upper()
    if t_cur < end_ms and mode == "ONLY_REDUCE":
        only_ms += end_ms - t_cur
    ratio = float(only_ms) / float(total_ms)
    return {"ok": True, "ratio": ratio, "lookback_hours": float(lookback_hours), "start_ms": start_ms, "end_ms": end_ms}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--summary-dir", default="")
    ap.add_argument("--only-reduce-lookback-hours", type=float, default=24.0)
    args = ap.parse_args()

    run_dir = Path(str(args.run_dir)).resolve()
    daily_rep_dir = run_dir / "daily_reports"
    cfg = _read_json(run_dir / "phase_e_config.json")

    daily_files = sorted(daily_rep_dir.glob("daily_summary_*.json"))
    days = []
    go = 0
    for p in daily_files:
        obj = _read_json(p)
        if not obj:
            continue
        ok = bool(obj.get("gate_ok", False) and obj.get("beta_scan_ok", False) and obj.get("exec_quality_ok", False))
        if ok:
            go += 1
        days.append({**obj, "ok": ok, "file": p.as_posix()})

    only_reduce = _only_reduce_ratio(run_dir, float(args.only_reduce_lookback_hours))
    out = {
        "run_dir": run_dir.as_posix(),
        "profile": str(cfg.get("profile", "") or ""),
        "days_total": len(days),
        "days_ok": int(go),
        "only_reduce": only_reduce,
        "days": days,
    }

    out_path = run_dir / "phase_e_summary.json"
    _write_json(out_path, out)
    if str(args.summary_dir or "").strip():
        sdir = Path(str(args.summary_dir)).resolve()
        sdir.mkdir(parents=True, exist_ok=True)
        _write_json(sdir / f"phase_e_summary_{run_dir.name}.json", out)
    print(json.dumps({"ok": True, "summary": out_path.as_posix()}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

