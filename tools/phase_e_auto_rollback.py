from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _to_int(x, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return int(default)


def _is_yes(v: str | None) -> bool:
    return str(v or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _control_plane_enforced() -> bool:
    return _is_yes(os.environ.get("PHASEE_CONTROL_PLANE_ENFORCE", "0"))


def _control_plane_unlocked() -> bool:
    if not _is_yes(os.environ.get("PHASEE_CONTROL_PLANE_UNLOCK", "0")):
        return False
    token = str(os.environ.get("PHASEE_CONTROL_PLANE_TOKEN", "") or "").strip()
    confirm = str(os.environ.get("PHASEE_CONTROL_PLANE_TOKEN_CONFIRM", "") or "").strip()
    return bool(token) and token == confirm


def _acquire_control_plane_lock() -> tuple[bool, str]:
    try:
        if os.name != "nt":
            from tools.runtime_env import get_lock_dir
            from tools.single_instance import lock_payload_json, try_acquire_flock

            p = Path(get_lock_dir()) / "phasee_control_plane.lock"
            ok, reason = try_acquire_flock(p, lock_payload_json())
            return bool(ok), str(reason)
        from tools.single_instance import try_acquire_windows_mutex

        ok, reason = try_acquire_windows_mutex("Global\\QuantSoSoFl-PhaseE-ControlPlane")
        return bool(ok), str(reason)
    except Exception:
        return False, "ERROR"


def _output_dir() -> Path:
    p = str(os.environ.get("OUTPUT_DIR", "") or "").strip()
    if p:
        return Path(p)
    return Path("/var/lib/quant-sosofl/phase_e_current")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _tail_jsonl(path: Path, max_bytes: int = 400000) -> list[dict]:
    if not path.exists():
        return []
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            start = max(0, size - int(max_bytes))
            f.seek(start, 0)
            data = f.read()
    except Exception:
        return []
    try:
        text = data.decode("utf-8", errors="ignore")
    except Exception:
        return []
    out: list[dict] = []
    for ln in text.splitlines():
        ln = (ln or "").strip()
        if not ln:
            continue
        if ln.startswith("\ufeff"):
            ln = ln.lstrip("\ufeff")
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _read_last_jsonl_obj(path: Path, max_bytes: int = 600000) -> dict:
    rows = _tail_jsonl(path, max_bytes=max_bytes)
    last = None
    last_ts = None
    for r in rows:
        if not isinstance(r, dict):
            continue
        ts = _to_int(r.get("ts_ms", 0), 0)
        if ts <= 0:
            continue
        if last_ts is None or ts >= int(last_ts):
            last_ts = int(ts)
            last = r
    return last if isinstance(last, dict) else {}


def _read_json(path: Path) -> dict:
    try:
        if not path.exists():
            return {}
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _read_policy_limits() -> tuple[dict, str]:
    rp = str(os.environ.get("RISK_POLICY_PATH", "") or "").strip()
    if not rp:
        return {}, ""
    p = Path(rp)
    if not p.is_absolute():
        p = _repo_root() / rp
    if not p.exists():
        return {}, p.as_posix()
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}, p.as_posix()
    if not isinstance(obj, dict):
        return {}, p.as_posix()
    lim = obj.get("limits", {}) if isinstance(obj.get("limits", {}), dict) else {}
    return lim if isinstance(lim, dict) else {}, p.as_posix()


def _set_ops_pause(out_dir: Path, pause_entries: bool, reason: str = "") -> None:
    p = out_dir / "ops_state.json"
    try:
        state = {}
        if p.exists():
            try:
                state = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                state = {}
        if not isinstance(state, dict):
            state = {}
        prev = str(state.get("reason", "") or "").strip()
        state["pause_entries"] = bool(pause_entries)
        state["ts_ms"] = _now_ms()
        r = str(reason or "").strip()
        if pause_entries:
            if r:
                state["reason"] = r
            else:
                state.pop("reason", None)
        else:
            if prev:
                state["last_reason"] = prev
            state.pop("reason", None)
            if r:
                state["last_reason"] = r
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception:
        return


def _read_env(path: Path) -> list[str]:
    if not path.exists():
        return []
    try:
        return [ln.rstrip("\n") for ln in path.read_text(encoding="utf-8", errors="ignore").splitlines()]
    except Exception:
        return []


def _read_env_value(lines: list[str], key: str) -> str:
    k = str(key).strip() + "="
    for ln in lines:
        s = str(ln or "").strip()
        if s.startswith(k):
            return s.split("=", 1)[1].strip()
    return ""


def _write_env(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(lines).rstrip() + "\n"
    path.write_text(text, encoding="utf-8")


def _set_env_kv(lines: list[str], kv: dict[str, str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for ln in lines:
        s = ln.strip()
        if not s or s.startswith("#") or "=" not in s:
            out.append(ln)
            continue
        k, _ = ln.split("=", 1)
        k = k.strip()
        if k in kv:
            out.append(f"{k}={kv[k]}")
            seen.add(k)
        else:
            out.append(ln)
    for k, v in kv.items():
        if k not in seen:
            out.append(f"{k}={v}")
    return out


def _alert_is_critical(a: dict) -> bool:
    sev = str(a.get("severity", "") or "").strip().upper()
    kind = str(a.get("kind", "") or "").strip().lower()
    if kind == "phase_e_daily_gate":
        return False
    if sev in {"CRITICAL", "P0"}:
        return True
    if "watchdog_killed" in kind or "fail_fast" in kind or "system_error" in kind:
        return True
    return False


def _recent_critical_alerts(alerts_path: Path, lookback_minutes: float) -> tuple[int, dict | None]:
    rows = _tail_jsonl(alerts_path, max_bytes=600000)
    now_ms = _now_ms()
    start_ms = now_ms - int(float(lookback_minutes) * 60 * 1000)
    cnt = 0
    last = None
    last_ts = None
    for a in rows:
        ts = _to_int(a.get("ts_ms", 0), 0)
        if ts <= 0 or ts < start_ms or ts > now_ms + 120000:
            continue
        if _alert_is_critical(a):
            cnt += 1
            if last_ts is None or ts >= int(last_ts):
                last_ts = int(ts)
                last = a
    return int(cnt), last


def _recent_risk_stats(risk_path: Path, lookback_minutes: float, only_reduce_day_cap: int) -> dict:
    rows = _tail_jsonl(risk_path, max_bytes=600000)
    now_ms = _now_ms()
    recent_start = now_ms - int(float(lookback_minutes) * 60 * 1000)
    day_start = now_ms - 24 * 3600 * 1000
    recent_halt = 0
    recent_only_reduce = 0
    day_only_reduce = 0
    last = None
    last_ts = None
    for r in rows:
        if not isinstance(r, dict):
            continue
        ts = _to_int(r.get("ts_ms", 0), 0)
        if ts <= 0:
            continue
        mode = str(r.get("new_mode", "") or "").upper()
        reason = str(r.get("reason", "") or "")
        is_forced_drill = ("FORCED" in reason.upper()) or (reason.strip().lower().endswith(":forced"))
        is_ops_pause = reason.strip().lower().startswith("ops_pause")
        if day_start <= ts <= now_ms + 120000:
            if mode == "ONLY_REDUCE":
                if (not is_forced_drill) and (not is_ops_pause):
                    day_only_reduce += 1
        if recent_start <= ts <= now_ms + 120000:
            if mode == "HALT":
                recent_halt += 1
            if mode == "ONLY_REDUCE":
                if (not is_forced_drill) and (not is_ops_pause):
                    recent_only_reduce += 1
        if last_ts is None or ts >= int(last_ts):
            last_ts = int(ts)
            last = r
    return {
        "recent_halt": int(recent_halt),
        "recent_only_reduce": int(recent_only_reduce),
        "day_only_reduce": int(day_only_reduce),
        "only_reduce_day_cap": int(only_reduce_day_cap),
        "last": last,
    }


def _append_alert(out_dir: Path, payload: dict) -> None:
    p = out_dir / "alerts.jsonl"
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        return


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--env-path", default="/etc/quant-sosofl/env.phase_e")
    ap.add_argument("--service", default="quant-sosofl-phasee-executor-loop.service")
    ap.add_argument("--lookback-minutes", type=float, default=30.0)
    ap.add_argument("--critical-cap", type=int, default=0)
    ap.add_argument("--only-reduce-day-cap", type=int, default=4)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not _is_yes(os.environ.get("PHASEE_AUTO_ROLLBACK_ENABLED", "0")):
        return 0

    out_dir = _output_dir()
    alerts_path = out_dir / "alerts.jsonl"
    risk_path = out_dir / "risk_events.jsonl"
    pnl_path = out_dir / "live_pnl_snapshot.jsonl"
    bundle = _read_json(out_dir / "decision_bundle.json")
    m14_path = out_dir / "m14_profitability_report.json"

    crit_cnt, crit_last = _recent_critical_alerts(alerts_path, float(args.lookback_minutes))
    risk_stats = _recent_risk_stats(risk_path, float(args.lookback_minutes), int(args.only_reduce_day_cap))

    limits, policy_path = _read_policy_limits()
    max_unreal = _to_float(limits.get("max_unrealized_loss_abs", 0.0), 0.0)
    max_daily = _to_float(limits.get("max_daily_loss_abs", 0.0), 0.0)
    last_pnl = _read_last_jsonl_obj(pnl_path, max_bytes=800000)
    acct = last_pnl.get("account") if isinstance(last_pnl.get("account"), dict) else {}
    today = last_pnl.get("today_income") if isinstance(last_pnl.get("today_income"), dict) else {}
    total_unreal = _to_float(acct.get("total_unrealized_pnl", 0.0), 0.0)
    today_net = _to_float(today.get("net_income", 0.0), 0.0)
    m14 = _read_json(m14_path)
    profit_ok = None
    profit_cat = ""
    bundle_meta = {}
    try:
        sigs = bundle.get("signals", {}) if isinstance(bundle.get("signals", {}), dict) else {}
        ps = sigs.get("profitability", None)
        if isinstance(ps, dict):
            if ps.get("ok", None) is not None:
                profit_ok = bool(ps.get("ok"))
            profit_cat = str(ps.get("category", "") or "").strip().upper()
        if isinstance(bundle, dict) and bundle:
            bundle_meta = {
                "present": True,
                "decision": str(bundle.get("decision", "") or "")[:16],
                "action": str(bundle.get("action", "") or "")[:16],
                "reasons": (bundle.get("reasons", []) if isinstance(bundle.get("reasons", []), list) else [])[:6],
            }
    except Exception:
        profit_ok = None
        profit_cat = ""
        bundle_meta = {}

    reasons: list[str] = []
    if crit_cnt > int(args.critical_cap):
        reasons.append(f"critical_recent={crit_cnt} cap={int(args.critical_cap)}")
    if int(risk_stats.get("recent_halt", 0)) > 0:
        reasons.append(f"halt_recent={int(risk_stats.get('recent_halt', 0))}")
    if int(risk_stats.get("day_only_reduce", 0)) > int(args.only_reduce_day_cap):
        reasons.append(
            f"only_reduce_24h={int(risk_stats.get('day_only_reduce', 0))} cap={int(args.only_reduce_day_cap)}"
        )
    if max_unreal > 0.0 and total_unreal <= -abs(float(max_unreal)):
        reasons.append(f"unrealized_loss={total_unreal:.2f} cap={-abs(float(max_unreal)):.2f} policy={policy_path}")
    if max_daily > 0.0 and today_net <= -abs(float(max_daily)):
        reasons.append(f"today_loss={today_net:.2f} cap={-abs(float(max_daily)):.2f} policy={policy_path}")
    if _is_yes(os.environ.get("PHASEE_AUTO_ROLLBACK_REQUIRE_M14_OK", "0")):
        if profit_ok is False:
            reasons.append(f"profitability_fail:{profit_cat or 'UNKNOWN'}")
        elif (profit_ok is None) and isinstance(m14, dict) and m14 and (not bool(m14.get("ok", True))):
            reasons.append("m14_fail")

    if not reasons:
        return 0

    env_path = Path(str(args.env_path))
    lines = _read_env(env_path)
    cur_confirm = _read_env_value(lines, "CONFIRM_EXECUTE_PLAN")
    cur_apply = _read_env_value(lines, "APPLY_EXECUTION_PLAN")
    cur_risk = _read_env_value(lines, "RISK_POLICY_PATH")
    cur_notional = _read_env_value(lines, "MAX_TOTAL_NOTIONAL")
    rollback_risk = str(os.environ.get("PHASEE_AUTO_ROLLBACK_RISK_POLICY_PATH", "") or "").strip()
    rollback_notional = str(os.environ.get("PHASEE_AUTO_ROLLBACK_MAX_TOTAL_NOTIONAL", "") or "").strip()
    rollback_exec_mode = str(os.environ.get("PHASEE_AUTO_ROLLBACK_EXECUTOR_MODE", "") or "").strip()

    kv: dict[str, str] = {}
    actions: list[str] = []
    if cur_confirm != "0":
        kv["CONFIRM_EXECUTE_PLAN"] = "0"
        actions.append("confirm_execute_plan=0")
    if cur_apply != "0":
        kv["APPLY_EXECUTION_PLAN"] = "0"
        actions.append("apply_execution_plan=0")
    if rollback_risk:
        kv["RISK_POLICY_PATH"] = rollback_risk
        actions.append("risk_policy_path")
    if rollback_notional:
        kv["MAX_TOTAL_NOTIONAL"] = rollback_notional
        actions.append("max_total_notional")
    if rollback_exec_mode:
        kv["EXECUTOR_MODE"] = rollback_exec_mode
        actions.append("executor_mode")

    _set_ops_pause(out_dir, True, reason="auto_rollback")

    if not kv:
        payload = {
                "ts_ms": _now_ms(),
                "kind": "phase_e_auto_rollback",
                "severity": "WARNING",
                "status": "PASS",
                "note": "already_restricted",
                "reasons": reasons[:6],
            }
        if isinstance(bundle_meta, dict) and bundle_meta:
            payload["decision_bundle"] = bundle_meta
        _append_alert(out_dir, payload)
        return 0

    if args.dry_run:
        payload = {
                "ts_ms": _now_ms(),
                "kind": "phase_e_auto_rollback",
                "severity": "WARNING",
                "status": "DRY_RUN",
                "note": "would_apply",
                "reasons": reasons[:6],
                "actions": actions,
            }
        if isinstance(bundle_meta, dict) and bundle_meta:
            payload["decision_bundle"] = bundle_meta
        _append_alert(out_dir, payload)
        return 2

    if _control_plane_enforced():
        ok_lock, lock_reason = _acquire_control_plane_lock()
        if not ok_lock:
            _append_alert(
                out_dir,
                {
                    "ts_ms": _now_ms(),
                    "kind": "phase_e_auto_rollback",
                    "severity": "WARNING",
                    "status": "SKIP",
                    "note": "control_plane_lock",
                    "lock_reason": lock_reason,
                    "reasons": reasons[:6],
                    "actions": actions,
                },
            )
            return 2
        if not _control_plane_unlocked():
            _append_alert(
                out_dir,
                {
                    "ts_ms": _now_ms(),
                    "kind": "phase_e_auto_rollback",
                    "severity": "WARNING",
                    "status": "SKIP",
                    "note": "control_plane_locked",
                    "reasons": reasons[:6],
                    "actions": actions,
                },
            )
            return 2

    new_lines = _set_env_kv(lines, kv)
    _write_env(env_path, new_lines)
    subprocess.run(["systemctl", "restart", str(args.service)], capture_output=True, text=True)

    payload = {
        "ts_ms": _now_ms(),
        "kind": "phase_e_auto_rollback",
        "severity": "WARNING",
        "status": "PASS",
        "note": "rollback_applied",
        "reasons": reasons[:6],
        "actions": actions,
    }
    if isinstance(m14, dict) and m14:
        payload["m14"] = {"ok": bool(m14.get("ok", False)), "status": str(m14.get("status", "") or "")[:32], "ts_ms": _to_int(m14.get("ts_ms", 0), 0)}
    if isinstance(bundle_meta, dict) and bundle_meta:
        payload["decision_bundle"] = bundle_meta
    if isinstance(crit_last, dict):
        payload["last_critical"] = {
            "ts_ms": _to_int(crit_last.get("ts_ms", 0), 0),
            "kind": str(crit_last.get("kind", "") or "")[:64],
            "status": str(crit_last.get("status", "") or "")[:32],
            "note": str(crit_last.get("note", "") or "")[:120],
            "severity": str(crit_last.get("severity", "") or "")[:16],
        }
    _append_alert(out_dir, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
