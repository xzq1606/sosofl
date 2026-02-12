import argparse
import json
import os
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _append_jsonl(path: Path, obj: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _output_dir(arg_output_dir: str) -> Path:
    if str(arg_output_dir or "").strip():
        return Path(str(arg_output_dir).strip())
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")


def _iter_gate_reports(out_root: Path) -> list[dict]:
    base = out_root / "acceptance_runs"
    if not base.exists() or not base.is_dir():
        return []
    rows: list[dict] = []
    for d in sorted([p for p in base.iterdir() if p.is_dir()], key=lambda x: x.name):
        rep_path = d / "production_gate_report.json"
        rep = _read_json(rep_path)
        if not isinstance(rep, dict) or not rep:
            continue
        ts_ms = int(rep.get("ts_ms", 0) or 0)
        rows.append(
            {
                "run_id": d.name,
                "ts_ms": ts_ms if ts_ms > 0 else None,
                "ok": bool(rep.get("ok")) if "ok" in rep else None,
                "failed": rep.get("failed", None),
                "fatal_error": rep.get("fatal_error", None),
                "fatal_error_detail": rep.get("fatal_error_detail", None),
                "profile": rep.get("profile", None),
                "output_dir": rep.get("output_dir", None),
                "report_path": rep_path.as_posix(),
            }
        )
    rows.sort(key=lambda x: int(x.get("ts_ms") or 0))
    return rows


def run(
    output_dir: str,
    *,
    lookback_hours: float = 24.0,
    keep_last: int = 400,
    min_consecutive_go: int = 0,
    write_latest: bool = True,
) -> dict:
    out_root = Path(str(output_dir).replace("\\", "/").strip() or "reports")
    now_ms = _now_ms()
    lookback_ms = int(float(lookback_hours) * 3600 * 1000)
    start_ms = now_ms - max(0, lookback_ms)

    rows = _iter_gate_reports(out_root)
    recent = [r for r in rows if (int(r.get("ts_ms") or 0) >= int(start_ms))]
    if keep_last > 0 and len(recent) > int(keep_last):
        recent = recent[-int(keep_last) :]

    consecutive_go = 0
    last_failure = None
    last = recent[-1] if recent else None
    for r in reversed(recent):
        if r.get("ok") is True and (r.get("failed") in (None, [], ())):
            consecutive_go += 1
            continue
        last_failure = r
        break

    ok_by_consecutive = None
    if min_consecutive_go > 0:
        ok_by_consecutive = bool(consecutive_go >= int(min_consecutive_go))

    rep = {
        "ts_ms": now_ms,
        "output_dir": out_root.as_posix(),
        "lookback_hours": float(lookback_hours),
        "window_start_ts_ms": int(start_ms),
        "window_end_ts_ms": int(now_ms),
        "runs_total": int(len(rows)),
        "runs_in_window": int(len(recent)),
        "consecutive_go": int(consecutive_go),
        "min_consecutive_go": int(min_consecutive_go),
        "ok_by_consecutive": ok_by_consecutive,
        "latest": last,
        "last_failure": last_failure,
        "recent_tail": recent[-50:],
    }

    out_dir = out_root / "evidence" / "production_gate"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    out_path = out_dir / f"production_gate_evidence_{ts}.json"
    out_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rep["report_path"] = out_path.as_posix()

    if write_latest:
        latest_path = out_dir / "production_gate_evidence_latest.json"
        latest_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        rep["latest_path"] = latest_path.as_posix()
    return rep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--lookback-hours", type=float, default=24.0)
    ap.add_argument("--keep-last", type=int, default=400)
    ap.add_argument("--min-consecutive-go", type=int, default=0)
    ap.add_argument("--no-write-latest", action="store_true")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--write-alert", action="store_true")
    args = ap.parse_args()

    out_root = _output_dir(args.output_dir)
    rep = run(
        str(out_root),
        lookback_hours=float(args.lookback_hours),
        keep_last=int(args.keep_last),
        min_consecutive_go=int(args.min_consecutive_go),
        write_latest=(not bool(args.no_write_latest)),
    )
    if bool(args.write_alert):
        status = "PASS" if rep.get("ok_by_consecutive") in (None, True) else "FAIL"
        note = f"consecutive_go={rep.get('consecutive_go')} min_required={rep.get('min_consecutive_go')} latest_run={((rep.get('latest') or {}) if isinstance(rep.get('latest'), dict) else {}).get('run_id')}"
        out_root2 = Path(str(rep.get("output_dir") or out_root)).resolve()
        cooldown_sec = int(float(os.environ.get("PHASEE_GATE_EVIDENCE_ALERT_COOLDOWN_SEC", "3600") or 3600))
        cooldown_sec = max(0, cooldown_sec)
        st_path = out_root2 / "evidence" / "production_gate" / "production_gate_evidence_alert_state.json"
        prev = _load_json(st_path) or {}
        prev_status = str(prev.get("status", "") or "")
        prev_ts_ms = int(prev.get("ts_ms", 0) or 0)
        now_ms = int(rep.get("ts_ms") or _now_ms())
        should_emit = True
        if prev_status == status and cooldown_sec > 0 and prev_ts_ms > 0 and (now_ms - prev_ts_ms) < cooldown_sec * 1000:
            should_emit = False
        if should_emit:
            _append_jsonl(
                out_root2 / "alerts.jsonl",
                {
                    "ts_ms": rep.get("ts_ms"),
                    "kind": "phase_e_production_gate_evidence",
                    "status": status,
                    "note": note,
                    "evidence_latest_path": rep.get("latest_path"),
                    "last_failure": rep.get("last_failure"),
                },
            )
            _write_json(st_path, {"ts_ms": now_ms, "status": status, "note": note})

    if bool(args.summary):
        summary = {
            "ts_ms": rep.get("ts_ms"),
            "output_dir": rep.get("output_dir"),
            "lookback_hours": rep.get("lookback_hours"),
            "runs_in_window": rep.get("runs_in_window"),
            "consecutive_go": rep.get("consecutive_go"),
            "latest_run_id": ((rep.get("latest") or {}) if isinstance(rep.get("latest"), dict) else {}).get("run_id"),
            "latest_ok": ((rep.get("latest") or {}) if isinstance(rep.get("latest"), dict) else {}).get("ok"),
            "last_failure_run_id": ((rep.get("last_failure") or {}) if isinstance(rep.get("last_failure"), dict) else {}).get(
                "run_id"
            ),
            "last_failure_failed": ((rep.get("last_failure") or {}) if isinstance(rep.get("last_failure"), dict) else {}).get(
                "failed"
            ),
            "latest_path": rep.get("latest_path"),
        }
        print(json.dumps(summary, ensure_ascii=False))
    else:
        print(json.dumps(rep, ensure_ascii=False))
    if rep.get("ok_by_consecutive") is False:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
