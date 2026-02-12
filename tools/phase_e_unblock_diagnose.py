from __future__ import annotations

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


def _tail_lines(path: Path, max_lines: int) -> list[str]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return []
    return lines[-max_lines:] if len(lines) > max_lines else lines


def _tail_jsonl(path: Path, max_lines: int) -> list[dict]:
    out: list[dict] = []
    for ln in _tail_lines(path, max_lines=max_lines):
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
            out.append(obj)
    return out


def _age_sec(ts_ms: int | None) -> int | None:
    if ts_ms is None:
        return None
    try:
        v = int(ts_ms)
    except Exception:
        return None
    if v <= 0:
        return None
    return int(max(0, (_now_ms() - v) // 1000))


def _as_bool(v) -> bool | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return bool(v)
    s = str(v).strip().lower()
    if s in {"true", "1", "yes", "y", "on"}:
        return True
    if s in {"false", "0", "no", "n", "off"}:
        return False
    return None


def _as_int(v) -> int | None:
    try:
        x = int(float(v or 0))
    except Exception:
        return None
    return x if x > 0 else None


def _last_event(rows: list[dict]) -> dict | None:
    for ev in reversed(rows or []):
        if isinstance(ev, dict) and ev:
            return ev
    return None


def _infer_ops_pause_actor(ops_ts_ms: int | None, alerts: list[dict], *, window_sec: int = 1800) -> dict | None:
    if ops_ts_ms is None:
        return None
    best = None
    best_dt = None
    for a in alerts or []:
        if not isinstance(a, dict):
            continue
        ts = _as_int(a.get("ts_ms"))
        if ts is None:
            continue
        dt = abs(int(ts) - int(ops_ts_ms))
        if dt > int(window_sec) * 1000:
            continue
        kind = str(a.get("kind", "") or "")
        if kind not in {"auto_remediate", "auto_remediate_unpause", "auto_remediate_skip"}:
            continue
        if best_dt is None or dt < int(best_dt):
            best_dt = dt
            best = a
    if not isinstance(best, dict) or not best:
        return None
    return {
        "kind": best.get("kind"),
        "status": best.get("status"),
        "note": best.get("note"),
        "ts_ms": best.get("ts_ms"),
        "age_sec": _age_sec(_as_int(best.get("ts_ms"))),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--max-alert-lines", type=int, default=20000)
    ap.add_argument("--max-risk-lines", type=int, default=5000)
    ap.add_argument("--max-exec-lines", type=int, default=8000)
    ap.add_argument("--pretty", action="store_true")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "/var/lib/quant-sosofl/phase_e_current"
    out = Path(output_dir)

    health = _read_json(out / "healthcheck.json") or {}
    ops_state = _read_json(out / "ops_state.json") or {}
    oms_state = _read_json(out / "oms_state.json") or {}

    health_pause = _as_bool(health.get("pause_entries"))
    ops_pause = _as_bool(ops_state.get("pause_entries"))
    ops_reason = str(ops_state.get("reason", "") or "").strip() or None
    ops_last_reason = str(ops_state.get("last_reason", "") or "").strip() or None
    health_ts = _as_int(health.get("ts_ms"))
    ops_ts = _as_int(ops_state.get("ts_ms"))
    oms_ts = _as_int(oms_state.get("ts_ms"))

    paused_effective = bool(health_pause is True or ops_pause is True)

    risk_events = _tail_jsonl(out / "risk_events.jsonl", max_lines=max(1, int(args.max_risk_lines)))
    last_risk_event = _last_event(risk_events)
    last_risk_ts = _as_int((last_risk_event or {}).get("ts_ms")) if isinstance(last_risk_event, dict) else None

    exec_events = _tail_jsonl(out / "executor_events.jsonl", max_lines=max(1, int(args.max_exec_lines)))
    last_risk_change = None
    for ev in reversed(exec_events):
        if not isinstance(ev, dict):
            continue
        if str(ev.get("kind", "") or "") != "RISK_MODE_CHANGED":
            continue
        last_risk_change = ev
        break

    alerts = _tail_jsonl(out / "alerts.jsonl", max_lines=max(1, int(args.max_alert_lines)))
    inferred_actor = {"kind": "ops_state_reason", "reason": ops_reason} if ops_reason else _infer_ops_pause_actor(ops_ts, alerts)

    diagnosis = {
        "ts_ms": _now_ms(),
        "output_dir": out.as_posix(),
        "mode": str(health.get("mode", "") or "").upper() or None,
        "pause_entries": bool(paused_effective),
        "pause_sources": {
            "healthcheck": {"pause_entries": health_pause, "ts_ms": health_ts, "age_sec": _age_sec(health_ts), "severity": health.get("severity")},
            "ops_state": {
                "pause_entries": ops_pause,
                "ts_ms": ops_ts,
                "age_sec": _age_sec(ops_ts),
                "reason": ops_reason,
                "last_reason": ops_last_reason,
                "inferred_actor": inferred_actor,
            },
        },
        "risk_mode": {
            "oms_state": {"risk_mode": oms_state.get("risk_mode"), "pause_entries": oms_state.get("pause_entries"), "ts_ms": oms_ts, "age_sec": _age_sec(oms_ts)},
            "last_risk_event": (None if not isinstance(last_risk_event, dict) else {**last_risk_event, "age_sec": _age_sec(last_risk_ts)}),
            "last_risk_change": last_risk_change,
        },
        "blocking_summary": None,
    }

    blockers: list[str] = []
    if health_pause is True:
        blockers.append("healthcheck.pause_entries=true")
    if ops_pause is True:
        blockers.append("ops_state.pause_entries=true")
    oms_mode = str(oms_state.get("risk_mode", "") or "").upper()
    if oms_mode and oms_mode != "NORMAL":
        blockers.append(f"oms_state.risk_mode={oms_mode}")
    if isinstance(last_risk_event, dict):
        ev_mode = str(last_risk_event.get("new_mode", "") or "").upper()
        if ev_mode and ev_mode != "NORMAL":
            blockers.append(f"risk_events.last.new_mode={ev_mode}")
    diagnosis["blocking_summary"] = {"blockers": blockers, "blocked": bool(blockers)}

    if bool(args.pretty):
        print(json.dumps(diagnosis, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(diagnosis, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
