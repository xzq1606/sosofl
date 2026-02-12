from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    for _ in range(3):
        try:
            return json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        except Exception:
            time.sleep(0.1)
    return None


def _read_json_debug(path: Path) -> dict:
    info: dict = {"path": _p(path), "exists": path.exists(), "size": None, "error": None}
    if not path.exists():
        return info
    try:
        info["size"] = int(path.stat().st_size)
    except Exception:
        pass
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore")
        info["prefix"] = raw[:200]
        json.loads(raw)
    except Exception as e:
        info["error"] = f"{type(e).__name__}: {e}"
    return info
    return obj if isinstance(obj, dict) else None


def _load_policy(path: str) -> dict:
    p = Path(str(path or "").strip())
    if not p:
        return {}
    if not p.is_absolute():
        p = (_repo_root() / p).resolve()
    obj = _read_json(p) or {}
    return obj if isinstance(obj, dict) else {}


def _policy_int(policy: dict, key: str, default: int) -> int:
    try:
        v = policy.get(key, None)
        return int(v) if v is not None else int(default)
    except Exception:
        return int(default)


def _policy_bool(policy: dict, key: str, default: bool) -> bool:
    v = policy.get(key, None)
    if v is None:
        return bool(default)
    if isinstance(v, bool):
        return bool(v)
    s = str(v).strip().lower()
    if s in {"1", "true", "yes", "y", "on"}:
        return True
    if s in {"0", "false", "no", "n", "off"}:
        return False
    return bool(default)


def _read_jsonl_tail(path: Path, max_bytes: int = 2 * 1024 * 1024) -> list[dict]:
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


def _to_int(x) -> int | None:
    if x is None:
        return None
    try:
        return int(x)
    except Exception:
        return None


def _age_sec(ts_ms: int | None, now_ms: int) -> int | None:
    if not ts_ms:
        return None
    try:
        ts = int(ts_ms)
    except Exception:
        return None
    if ts <= 0:
        return None
    return int(max(0, (now_ms - ts) // 1000))


def _p(path: Path) -> str:
    try:
        return str(path.resolve()).replace("\\", "/")
    except Exception:
        return str(path).replace("\\", "/")


def _append_alert(output_dir: Path, kind: str, status: str, note: str | None = None, **extra) -> None:
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        payload = {"ts_ms": _now_ms(), "kind": kind, "status": status, "note": note}
        payload.update(extra)
        with (output_dir / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        return


def _pick_latest_private_probe(events: list[dict]) -> dict | None:
    last = None
    last_ts = None
    for ev in events:
        if str(ev.get("kind", "") or "") != "BINANCE_PRIVATE_PROBE":
            continue
        ts = _to_int(ev.get("ts_ms", None))
        if ts is None:
            continue
        if last_ts is None or ts >= last_ts:
            last_ts = ts
            last = ev
    return last if isinstance(last, dict) else None


def _any_kind_recent(events: list[dict], kind: str, since_ms: int) -> bool:
    for ev in events:
        if str(ev.get("kind", "") or "") != kind:
            continue
        ts = _to_int(ev.get("ts_ms", None))
        if ts is None:
            continue
        if ts >= since_ms:
            return True
    return False


def _latest_kind_since(events: list[dict], kind: str, since_ms: int) -> dict | None:
    last = None
    last_ts = None
    for ev in events:
        if str(ev.get("kind", "") or "") != kind:
            continue
        ts = _to_int(ev.get("ts_ms", None))
        if ts is None or ts < since_ms:
            continue
        if last_ts is None or ts >= last_ts:
            last_ts = ts
            last = ev
    return last if isinstance(last, dict) else None


def _is_ignorable_call_failed(ev: dict) -> bool:
    if not isinstance(ev, dict):
        return False
    name = str(ev.get("name", "") or "").strip().lower()
    breaker_key = str(ev.get("breaker_key", "") or "").strip().lower()
    err = str(ev.get("error", "") or "")
    if "-2013" in err and "Order does not exist" in err and breaker_key in {"order_read", "order_query"}:
        return True
    if "-2013" in err and "Order does not exist" in err and "query" in name:
        return True
    if "-2011" in err and "Unknown order sent" in err and breaker_key in {"order_write", "order_cancel"}:
        return True
    if "-2011" in err and "Unknown order sent" in err and "cancel" in name:
        return True
    return False


def _redact_event(ev: dict | None) -> dict | None:
    if not isinstance(ev, dict):
        return None
    out: dict = {}
    for k, v in ev.items():
        key = str(k)
        up = key.upper()
        if "SECRET" in up or "SIGNATURE" in up or "API_KEY" in up or "PASSPHRASE" in up or "TOKEN" in up or "PASSWORD" in up:
            continue
        if isinstance(v, (dict, list)):
            continue
        if isinstance(v, str) and len(v) > 200:
            out[key] = v[:200] + "...[truncated]"
        else:
            out[key] = v
    if "kind" not in out and "kind" in ev:
        out["kind"] = ev.get("kind")
    if "ts_ms" not in out and "ts_ms" in ev:
        out["ts_ms"] = ev.get("ts_ms")
    return out


def _latest_gate_report_path(output_dir: Path) -> Path | None:
    runs = output_dir / "acceptance_runs"
    if not runs.exists() or not runs.is_dir():
        return None
    best = None
    best_ts = None
    for p in runs.glob("*/production_gate_report.json"):
        rep = _read_json(p) or {}
        ts = _to_int(rep.get("ts_ms", None))
        if ts is None:
            continue
        if best_ts is None or ts > best_ts:
            best_ts = ts
            best = p
    return best


def _read_decision_bundle(output_dir: Path, decision_bundle_path: str = "") -> dict:
    s = str(decision_bundle_path or "").strip()
    if not s:
        p = output_dir / "decision_bundle.json"
    else:
        p = Path(s)
        if not p.is_absolute():
            p = output_dir / p
    obj = _read_json(p) or {}
    return obj if isinstance(obj, dict) else {}


def _decision_bundle_allows_apply(decision_bundle: dict, gate_recent_ok: bool | None) -> tuple[bool, str]:
    if not isinstance(decision_bundle, dict) or not decision_bundle:
        return False, "missing_decision_bundle"
    decision = str(decision_bundle.get("decision", "") or "").strip().upper()
    action = str(decision_bundle.get("action", "") or "").strip().upper()
    freeze_change = bool(decision_bundle.get("freeze_change", False))
    suggested = decision_bundle.get("suggested_actions", [])
    suggested = suggested if isinstance(suggested, list) else []
    deny = {"DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO"}
    for a in suggested:
        if not isinstance(a, dict):
            continue
        nm = str(a.get("action", "") or "").strip().upper()
        if nm == "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO" and gate_recent_ok is True:
            continue
        if nm in deny:
            return False, f"suggested_action={nm}"
    if action and action != "CONTINUE":
        return False, f"action={action}"
    return True, "PASS"


def _gate_ok_recent(output_dir: Path, now_ms: int, max_age_sec: int) -> tuple[bool | None, dict]:
    runs = output_dir / "acceptance_runs"
    if not runs.exists() or not runs.is_dir():
        return None, {"path": "", "present": False, "ts_ms": None, "age_sec": None, "ok": None}
    candidates = []
    for p in runs.glob("*/production_gate_report.json"):
        rep = _read_json(p) or {}
        ts = _to_int(rep.get("ts_ms", None))
        ok = rep.get("ok", None)
        ok = bool(ok) if ok is not None else None
        if ts is None:
            continue
        candidates.append((int(ts), ok, p))
    if not candidates:
        return None, {"path": "", "present": False, "ts_ms": None, "age_sec": None, "ok": None}
    candidates.sort(key=lambda x: x[0], reverse=True)
    best = candidates[0]
    for ts, ok, p in candidates[:12]:
        age = _age_sec(ts, now_ms=now_ms)
        if ok is True and age is not None and age <= int(max_age_sec):
            return True, {"path": _p(p), "present": True, "ts_ms": ts, "age_sec": age, "ok": True}
        best = (ts, ok, p)
    ts, ok, p = best
    age = _age_sec(ts, now_ms=now_ms)
    return False, {"path": _p(p), "present": True, "ts_ms": ts, "age_sec": age, "ok": ok}


def _ops_pause_off(output_dir: Path) -> int:
    root = _repo_root()
    env = dict(os.environ)
    env["OUTPUT_DIR"] = str(output_dir)
    env["OPS_PAUSE_REASON"] = str(env.get("OPS_PAUSE_REASON", "") or "").strip() or "oneclick_resume"
    env["PYTHONPATH"] = str(root)
    p = subprocess.run([sys.executable, "-m", "tools.ops_pause", "off"], cwd=str(root), env=env)
    return int(p.returncode)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oneclick_resume")
    ap.add_argument("--output-dir", default="", help="覆盖 OUTPUT_DIR（默认读取环境变量）")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--require-decision-bundle-go", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--decision-bundle-path", default="")
    ap.add_argument("--policy", default="configs/oneclick_resume_policy.json")
    ap.add_argument("--window-sec", type=int, default=-1)
    ap.add_argument("--probe-max-age-sec", type=int, default=-1)
    ap.add_argument("--require-gate", action=argparse.BooleanOptionalAction, default=None)
    ap.add_argument("--gate-max-age-sec", type=int, default=-1)
    args = ap.parse_args(argv)

    policy = _load_policy(str(args.policy))
    window_sec_cfg = _policy_int(policy, "window_sec", 600)
    probe_max_age_cfg = _policy_int(policy, "probe_max_age_sec", 120)
    require_gate_cfg = _policy_bool(policy, "require_gate", True)
    gate_max_age_cfg = _policy_int(policy, "gate_max_age_sec", 3600)

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    output_dir = Path(out)
    now_ms = _now_ms()
    window_sec_raw = int(args.window_sec)
    window_sec = max(60, window_sec_cfg if window_sec_raw < 0 else window_sec_raw)
    since_ms = now_ms - window_sec * 1000

    health_path = output_dir / "healthcheck.json"
    health = _read_json(health_path) or {}
    pause_entries = bool(health.get("pause_entries", False))
    ops_pause_reason = health.get("ops_pause_reason", None)
    ops_pause_reason = str(ops_pause_reason) if ops_pause_reason is not None else None
    health_ts = _to_int(health.get("ts_ms", None))
    health_age = _age_sec(health_ts, now_ms=now_ms) if health_ts else None

    events = _read_jsonl_tail(output_dir / "executor_events.jsonl")
    private_probe = _pick_latest_private_probe(events)
    probe_ts = _to_int((private_probe or {}).get("ts_ms", None))
    probe_age = _age_sec(probe_ts, now_ms=now_ms) if probe_ts else None
    probe_ok = bool((private_probe or {}).get("ok", False)) if isinstance(private_probe, dict) else False
    open_orders_ok = bool((private_probe or {}).get("open_orders_ok", False)) if isinstance(private_probe, dict) else False
    positions_ok = bool((private_probe or {}).get("positions_ok", False)) if isinstance(private_probe, dict) else False

    last_call_failed_any = _latest_kind_since(events, "BINANCE_CALL_FAILED", since_ms=since_ms)
    last_call_failed_blocking = None
    has_call_failed_blocking = False
    for ev in events:
        if str(ev.get("kind", "") or "") != "BINANCE_CALL_FAILED":
            continue
        ts = _to_int(ev.get("ts_ms", None))
        if ts is None or ts < since_ms:
            continue
        if _is_ignorable_call_failed(ev):
            continue
        has_call_failed_blocking = True
        if last_call_failed_blocking is None or ts >= int(last_call_failed_blocking.get("ts_ms", 0) or 0):
            last_call_failed_blocking = ev
    has_conn_failed = False
    for ev in events:
        if str(ev.get("kind", "") or "") != "BINANCE_CONNECTIVITY":
            continue
        ts = _to_int(ev.get("ts_ms", None))
        if ts is None or ts < since_ms:
            continue
        ok = ev.get("ok", None)
        if ok is False:
            has_conn_failed = True
            break
    has_private_probe_failed = False
    for ev in reversed(events):
        if str(ev.get("kind", "") or "") != "BINANCE_PRIVATE_PROBE":
            continue
        ts = _to_int(ev.get("ts_ms", None))
        if ts is None:
            continue
        if ts < since_ms:
            break
        ok = ev.get("ok", None)
        has_private_probe_failed = bool(ok is False)
        break

    gate_max_age_raw = int(args.gate_max_age_sec)
    gate_max_age_sec = gate_max_age_cfg if gate_max_age_raw < 0 else gate_max_age_raw
    gate_recent_ok, gate_info = _gate_ok_recent(output_dir, now_ms=now_ms, max_age_sec=int(gate_max_age_sec))
    db_s = str(args.decision_bundle_path or "").strip()
    if not db_s:
        db_path = output_dir / "decision_bundle.json"
    else:
        db_path = Path(db_s)
        if not db_path.is_absolute():
            db_path = output_dir / db_path
    decision_bundle_debug = _read_json_debug(db_path)
    decision_bundle = _read_json(db_path) if bool(args.require_decision_bundle_go) else {}
    decision_bundle = (decision_bundle or {}) if isinstance(decision_bundle, dict) else {}
    decision_bundle_ok, decision_bundle_msg = _decision_bundle_allows_apply(decision_bundle, gate_recent_ok=gate_recent_ok) if bool(args.require_decision_bundle_go) else (True, "SKIP")

    blockers: list[str] = []
    if not pause_entries:
        blockers.append("pause_entries=false")
    if ops_pause_reason and ops_pause_reason.strip():
        r = ops_pause_reason.strip().lower()
        if "execute_plan_missing_stop" in r or "missing_stop" in r:
            blockers.append("pause_reason_missing_stop")
    if health_age is None or health_age > 120:
        blockers.append("healthcheck_stale")
    if not (probe_ok and open_orders_ok and positions_ok):
        blockers.append("private_probe_not_ok")
    probe_max_age_raw = int(args.probe_max_age_sec)
    probe_max_age_sec = probe_max_age_cfg if probe_max_age_raw < 0 else probe_max_age_raw
    if probe_age is None or probe_age > int(probe_max_age_sec):
        blockers.append("private_probe_stale")
    if has_conn_failed:
        blockers.append("connectivity_failed_recent")
    if has_private_probe_failed:
        blockers.append("private_probe_failed_recent")
    if has_call_failed_blocking:
        blockers.append("binance_call_failed_recent")
    require_gate = require_gate_cfg if args.require_gate is None else bool(args.require_gate)
    if require_gate:
        if gate_recent_ok is not True:
            blockers.append("production_gate_not_recent_ok")
    if bool(args.require_decision_bundle_go) and decision_bundle_ok is not True:
        blockers.append(f"decision_bundle_block:{decision_bundle_msg}")

    allowed = len(blockers) == 0
    status = "RESUME_ALLOWED" if allowed else "RESUME_BLOCKED"
    if ops_pause_reason and ops_pause_reason.strip():
        status = f"{status} (pause_reason={ops_pause_reason})"

    payload = {
        "schema": "oneclick_resume_v1",
        "status": status,
        "allowed": allowed,
        "blockers": blockers,
        "evidence": {
            "healthcheck": {"path": _p(health_path), "ts_ms": health_ts, "age_sec": health_age, "pause_entries": pause_entries},
            "private_probe": {"ts_ms": probe_ts, "age_sec": probe_age, "ok": probe_ok, "open_orders_ok": open_orders_ok, "positions_ok": positions_ok},
            "production_gate": gate_info,
            "decision_bundle": {
                "path": _p(db_path),
                "decision": (str(decision_bundle.get("decision", "") or "").strip() or None) if isinstance(decision_bundle, dict) else None,
                "action": (str(decision_bundle.get("action", "") or "").strip() or None) if isinstance(decision_bundle, dict) else None,
                "freeze_change": (bool(decision_bundle.get("freeze_change", False)) if isinstance(decision_bundle, dict) else None),
                "ok": (bool(decision_bundle_ok) if decision_bundle_ok is not None else None),
                "detail": decision_bundle_msg,
                "enforced": bool(args.require_decision_bundle_go),
                "debug": decision_bundle_debug,
            },
            "last_binance_call_failed_any": _redact_event(last_call_failed_any),
            "last_binance_call_failed_blocking": _redact_event(last_call_failed_blocking),
        },
        "suggested_action": "ops_pause off" if allowed else None,
    }

    applied = None
    if bool(args.apply):
        if allowed:
            rc = _ops_pause_off(output_dir)
            applied = {"attempted": True, "returncode": rc, "ok": rc == 0}
            _append_alert(output_dir, "oneclick_resume_apply", "PASS" if rc == 0 else "FAIL", None, blockers=blockers)
        else:
            applied = {"attempted": False, "reason": "blocked", "blockers": blockers}
            _append_alert(output_dir, "oneclick_resume_apply", "SKIP", "blocked", blockers=blockers)
        payload["applied"] = applied

    if args.format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(status)
    ev = payload["evidence"]
    gp = ev["production_gate"]
    print(
        f"EVIDENCE health={ev['healthcheck']['path']} ts_ms={ev['healthcheck']['ts_ms']} "
        f"probe_ts_ms={ev['private_probe']['ts_ms']} "
        f"gate_report={gp.get('path','')} gate_ts_ms={gp.get('ts_ms', None)}"
    )
    if not allowed:
        print("BLOCKERS " + ",".join(blockers))
        lcf = ev.get("last_binance_call_failed_blocking") or ev.get("last_binance_call_failed_any")
        if isinstance(lcf, dict) and lcf:
            print("LAST_CALL_FAILED " + json.dumps(lcf, ensure_ascii=False))
    if applied is not None:
        print("APPLIED " + json.dumps(applied, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
