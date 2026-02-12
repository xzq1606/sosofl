from __future__ import annotations

import argparse
import bisect
import json
import os
import time
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _file_age_sec(p: Path) -> float | None:
    if not p.exists():
        return None
    try:
        st = p.stat()
        return float(max(0.0, time.time() - float(st.st_mtime)))
    except Exception:
        return None


def _tail_jsonl_ts(path: Path, max_lines: int = 800) -> list[int]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()[-int(max_lines) :]
    except Exception:
        return []
    out: list[int] = []
    for ln in lines:
        ln = (ln or "").strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        ts = obj.get("ts_ms", None)
        try:
            t = int(ts)
        except Exception:
            continue
        if t > 0:
            out.append(t)
    out.sort()
    return out


def _coverage_and_gap(ts_ms: list[int]) -> dict:
    if len(ts_ms) < 2:
        return {"count": int(len(ts_ms)), "coverage_sec": 0.0, "max_gap_sec": None}
    start = int(ts_ms[0])
    end = int(ts_ms[-1])
    max_gap = 0
    prev = start
    for t in ts_ms[1:]:
        gap = int(t) - int(prev)
        if gap > max_gap:
            max_gap = gap
        prev = int(t)
    return {"count": int(len(ts_ms)), "coverage_sec": float(max(0, end - start)) / 1000.0, "max_gap_sec": float(max_gap) / 1000.0}


def _select_recent_ts(ts_ms: list[int], window_sec: float, max_gap_sec: float) -> list[int]:
    if not ts_ms:
        return []
    end_ms = int(ts_ms[-1])
    start_ms = end_ms - int(float(window_sec) * 1000.0)
    idx = bisect.bisect_left(ts_ms, start_ms)
    out = ts_ms[idx:]
    if idx > 0:
        prev = int(ts_ms[idx - 1])
        if int(start_ms) - int(prev) <= int(float(max_gap_sec) * 1000.0):
            out = [prev, *out]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--healthcheck-max-age-sec", type=float, default=300.0)
    ap.add_argument("--min-pnl-snapshots", type=int, default=3)
    ap.add_argument("--min-pnl-coverage-sec", type=float, default=300.0)
    ap.add_argument("--max-pnl-gap-sec", type=float, default=180.0)
    args = ap.parse_args()

    run_dir = Path(str(args.run_dir)).resolve()
    healthcheck = run_dir / "healthcheck.json"
    oms_state = run_dir / "oms_state.json"
    risk_events = run_dir / "risk_events.jsonl"
    executor_events = run_dir / "executor_events.jsonl"
    pnl_snapshots = run_dir / "live_pnl_snapshot.jsonl"

    hc_age = _file_age_sec(healthcheck)
    pnl_ts = _tail_jsonl_ts(pnl_snapshots)
    pnl_ts_recent = _select_recent_ts(pnl_ts, float(args.min_pnl_coverage_sec), float(args.max_pnl_gap_sec))
    pnl_stat = _coverage_and_gap(pnl_ts_recent)
    pnl_gap_ok = (pnl_stat.get("max_gap_sec") is not None) and (float(pnl_stat.get("max_gap_sec") or 0.0) <= float(args.max_pnl_gap_sec))
    pnl_coverage_ok = float(pnl_stat.get("coverage_sec") or 0.0) >= float(args.min_pnl_coverage_sec)
    pnl_count_ok = int(pnl_stat.get("count") or 0) >= int(args.min_pnl_snapshots)

    checks = {
        "run_dir_exists": run_dir.exists(),
        "healthcheck_present": healthcheck.exists(),
        "healthcheck_age_sec": hc_age,
        "healthcheck_age_ok": (hc_age is not None and hc_age <= float(args.healthcheck_max_age_sec)),
        "oms_state_present": oms_state.exists(),
        "live_pnl_snapshot_present": pnl_snapshots.exists(),
        "live_pnl_snapshot_count": int(pnl_stat.get("count") or 0),
        "live_pnl_snapshot_coverage_sec": float(pnl_stat.get("coverage_sec") or 0.0),
        "live_pnl_snapshot_max_gap_sec": pnl_stat.get("max_gap_sec", None),
        "live_pnl_snapshot_count_ok": bool(pnl_count_ok),
        "live_pnl_snapshot_coverage_ok": bool(pnl_coverage_ok),
        "live_pnl_snapshot_gap_ok": bool(pnl_gap_ok),
        "risk_events_present": risk_events.exists(),
        "risk_events_nonempty": (risk_events.exists() and risk_events.stat().st_size > 0),
        "executor_events_present": executor_events.exists(),
    }

    ok = bool(
        checks["run_dir_exists"]
        and checks["healthcheck_present"]
        and checks["healthcheck_age_ok"]
        and checks["oms_state_present"]
        and checks["risk_events_present"]
        and checks["executor_events_present"]
        and checks["live_pnl_snapshot_present"]
        and checks["live_pnl_snapshot_count_ok"]
        and checks["live_pnl_snapshot_coverage_ok"]
        and checks["live_pnl_snapshot_gap_ok"]
    )
    out = {
        "ok": ok,
        "ts_ms": _utc_ms(),
        "run_dir": run_dir.as_posix(),
        "thresholds": {
            "healthcheck_max_age_sec": float(args.healthcheck_max_age_sec),
            "min_pnl_snapshots": int(args.min_pnl_snapshots),
            "min_pnl_coverage_sec": float(args.min_pnl_coverage_sec),
            "max_pnl_gap_sec": float(args.max_pnl_gap_sec),
        },
        "checks": checks,
    }
    if run_dir.exists():
        try:
            (run_dir / "daily_reports").mkdir(parents=True, exist_ok=True)
            (run_dir / "daily_reports" / f"phase_e_precheck_{time.strftime('%Y%m%d')}.json").write_text(
                json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        except Exception:
            pass

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
