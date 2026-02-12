from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _tail_jsonl(path: Path, max_lines: int = 20000) -> list[dict]:
    if not path.exists():
        return []
    out: list[dict] = []
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            start = max(0, size - 2_000_000)
            f.seek(start, 0)
            data = f.read()
    except Exception:
        return []
    try:
        text = data.decode("utf-8", errors="ignore")
    except Exception:
        return []
    for ln in text.splitlines()[-max_lines:]:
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


def _extract_categories(health: dict) -> set[str]:
    cats: set[str] = set()
    conn = health.get("connectivity", {}) if isinstance(health.get("connectivity", {}), dict) else {}
    for x in (conn.get("failed_categories", []) or []):
        s = str(x or "").strip().upper()
        if s:
            cats.add(s)
    api = health.get("api", {}) if isinstance(health.get("api", {}), dict) else {}
    failures = api.get("failures", []) if isinstance(api.get("failures", []), list) else []
    for f in failures:
        if not isinstance(f, dict):
            continue
        s = str(f.get("category", "") or "").strip().upper()
        if s:
            cats.add(s)
    return cats


def _count_loops(events: list[dict], since_ms: int) -> tuple[int, int, int]:
    loops = 0
    plan_runs = 0
    plan_fail = 0
    for e in events or []:
        if not isinstance(e, dict):
            continue
        ts = int(float(e.get("ts_ms", 0) or 0))
        if ts < since_ms:
            continue
        kind = str(e.get("kind", "") or "").strip().upper()
        if kind == "EXECUTOR_START":
            loops += 1
        if kind == "PLAN_EXECUTOR_RUN":
            plan_runs += 1
            rc = e.get("returncode", None)
            try:
                irc = int(rc) if rc is not None else 0
            except Exception:
                irc = 0
            if irc != 0:
                plan_fail += 1
    return loops, plan_runs, plan_fail


def _count_event_kinds(events: list[dict], since_ms: int, kinds: set[str]) -> int:
    n = 0
    for e in events or []:
        if not isinstance(e, dict):
            continue
        ts = int(float(e.get("ts_ms", 0) or 0))
        if ts < since_ms:
            continue
        kind = str(e.get("kind", "") or "").strip().upper()
        if kind in kinds:
            n += 1
    return n


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--window-minutes", type=int, default=30)
    ap.add_argument("--max-error-rate", type=float, default=0.05)
    ap.add_argument("--min-loops", type=int, default=10)
    ap.add_argument("--max-healthcheck-age-sec", type=int, default=180)
    ap.add_argument("--require-live-mode", action="store_true")
    ap.add_argument("--require-pause-entries-false", action="store_true")
    ap.add_argument("--forbid-categories", default="AUTH,TIME_SKEW,RESTRICTED_LOCATION,NETWORK_RESTRICTED")
    ap.add_argument("--write-report", default="")
    args = ap.parse_args(argv)

    output_dir = str(args.output_dir or os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir).resolve()
    now_ms = _utc_ms()
    since_ms = now_ms - int(args.window_minutes) * 60_000

    health_path = out_root / "healthcheck.json"
    health = _load_json(health_path) or {}
    exec_events_path = out_root / "executor_events.jsonl"
    alerts_path = out_root / "alerts.jsonl"

    exec_events = _tail_jsonl(exec_events_path)
    alerts = _tail_jsonl(alerts_path)

    reasons: list[str] = []
    if not health:
        reasons.append(f"missing_healthcheck: {health_path.as_posix()}")
    else:
        try:
            age_sec = int((now_ms - int(float(health.get('ts_ms', 0) or 0))) / 1000)
        except Exception:
            age_sec = 10**9
        if age_sec > int(args.max_healthcheck_age_sec):
            reasons.append(f"healthcheck_too_old: age_sec={age_sec} > {int(args.max_healthcheck_age_sec)}")

        mode = str(health.get("mode", "") or "").strip().upper()
        if bool(args.require_live_mode) and mode != "LIVE":
            reasons.append(f"mode_not_live: {mode}")

        if bool(args.require_pause_entries_false) and bool(health.get("pause_entries", False)):
            reasons.append("pause_entries_true")

        forbid = {s.strip().upper() for s in str(args.forbid_categories or "").split(",") if s.strip()}
        cats = _extract_categories(health)
        hit = sorted([c for c in cats if c in forbid])
        if hit:
            reasons.append("forbidden_categories: " + ",".join(hit))

        api = health.get("api", {}) if isinstance(health.get("api", {}), dict) else {}
        probe = api.get("probe", None)
        if isinstance(probe, dict) and ("ok" in probe) and (not bool(probe.get("ok", True))):
            err = str(probe.get("error", "") or probe.get("stdout", "") or "").strip()
            if len(err) > 240:
                err = err[:240] + "…"
            reasons.append(f"private_api_probe_not_ok: {err if err else 'unknown'}")

        conn = health.get("connectivity", {}) if isinstance(health.get("connectivity", {}), dict) else {}
        if isinstance(conn, dict) and ("ok" in conn) and (not bool(conn.get("ok", True))):
            reasons.append("connectivity_not_ok")

    loops, plan_runs, plan_fail = _count_loops(exec_events, since_ms)
    soft_fail_kinds = {"PNL_SNAPSHOT_FETCH_FAILED", "INCOME_EVENTS_UPDATE_FAILED"}
    soft_fail = _count_event_kinds(exec_events, since_ms, soft_fail_kinds)

    loop_fail_alerts = 0
    for a in alerts:
        if not isinstance(a, dict):
            continue
        ts = int(float(a.get("ts_ms", 0) or 0))
        if ts < since_ms:
            continue
        kind = str(a.get("kind", "") or "").strip().lower()
        if kind == "executor_loop_iteration_failed":
            loop_fail_alerts += 1

    denom = max(loops, 1)
    failures = int(plan_fail) + int(soft_fail) + int(loop_fail_alerts)
    error_rate = float(failures) / float(denom)

    if loops < int(args.min_loops):
        reasons.append(f"insufficient_loops: loops={loops} < {int(args.min_loops)} (window_minutes={int(args.window_minutes)})")

    if error_rate > float(args.max_error_rate):
        reasons.append(f"error_rate_too_high: {error_rate:.3f} > {float(args.max_error_rate):.3f}")

    report = {
        "stage": "A_testnet_live_gate",
        "ts_ms": now_ms,
        "ok": (len(reasons) == 0),
        "output_dir": out_root.as_posix(),
        "window": {"since_ms": since_ms, "minutes": int(args.window_minutes)},
        "metrics": {
            "loops": int(loops),
            "plan_runs": int(plan_runs),
            "plan_fail": int(plan_fail),
            "soft_fail": int(soft_fail),
            "loop_fail_alerts": int(loop_fail_alerts),
            "failures": int(failures),
            "error_rate": float(error_rate),
        },
        "files": {
            "healthcheck": health_path.as_posix(),
            "executor_events": exec_events_path.as_posix(),
            "alerts": alerts_path.as_posix(),
        },
        "reasons": reasons,
    }

    write_report = str(args.write_report or "").strip()
    if write_report:
        p = Path(write_report).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())

