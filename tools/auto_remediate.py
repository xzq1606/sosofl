import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")

def _state_root() -> Path:
    try:
        from tools.runtime_env import get_state_dir

        return Path(get_state_dir())
    except Exception:
        return _output_root()


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _load_jsonl(path: Path, limit: int = 20000) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    if len(lines) > limit:
        lines = lines[-limit:]
    out: list[dict] = []
    for ln in lines:
        if ln.startswith("\ufeff"):
            ln = ln.lstrip("\ufeff")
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


def _append_alert(kind: str, status: str, note: str | None = None, **extra):
    try:
        out = _output_root()
        out.mkdir(parents=True, exist_ok=True)
        payload = {"ts_ms": int(time.time() * 1000), "kind": kind, "status": status, "note": note}
        payload.update(extra)
        with (out / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _safe_int(x, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return default


def _compute_overall(now_ms: int) -> tuple[str, list[str], dict]:
    out = _output_root()
    health = _load_json(out / "healthcheck.json") or {}
    pause_entries = health.get("pause_entries", None) if isinstance(health, dict) else None
    mode = str(health.get("mode", "") or "").upper() if isinstance(health, dict) else ""

    snap = None
    snaps = _load_jsonl(out / "live_pnl_snapshot.jsonl", limit=5000)
    for x in reversed(snaps):
        if isinstance(x, dict):
            snap = x
            break
    snap_ts = _safe_int((snap or {}).get("ts_ms"), 0) if isinstance(snap, dict) else 0
    snap_age_sec = int(max(0, (now_ms - snap_ts) // 1000)) if snap_ts > 0 else None

    recon = None
    recons = _load_jsonl(out / "reconciliation_report.jsonl", limit=5000)
    for x in reversed(recons):
        if isinstance(x, dict):
            recon = x
            break
    recon_sev = str((recon or {}).get("severity", "") or "").upper() if isinstance(recon, dict) else ""

    risk = None
    risks = _load_jsonl(out / "risk_events.jsonl", limit=5000)
    for x in reversed(risks):
        if isinstance(x, dict):
            risk = x
            break
    risk_mode = str((risk or {}).get("new_mode", "") or "").upper() if isinstance(risk, dict) else ""

    def _bad_alert_count(hours: float) -> int:
        cutoff_ms = now_ms - int(hours * 3600 * 1000)
        bad = 0
        for a in _load_jsonl(out / "alerts.jsonl", limit=20000):
            ts = _safe_int(a.get("ts_ms", 0), 0)
            if ts < cutoff_ms:
                continue
            kind = str(a.get("kind", "") or "")
            status = str(a.get("status", "") or "").upper()
            note = str(a.get("note", "") or "").upper()
            if status in {"FAIL", "ERROR"}:
                if kind in {"auto_remediate", "auto_remediate_skip", "auto_remediate_unpause"}:
                    continue
                if kind == "m6_watch_progress":
                    continue
                if kind.startswith("phase_e_"):
                    continue
                if kind in {"unrealized_loss_warn"}:
                    continue
                bad += 1
                continue
            if kind in {"fail_fast", "watchdog_too_many_restarts", "watchdog_killed_stale_loop"}:
                bad += 1
                continue
            if kind in {"supervisor_fast_gate_end", "autorun_fast_gate_end", "m6_watch_progress"} and note.startswith("FAIL"):
                bad += 1
                continue
        return bad

    bad_2h = _bad_alert_count(2.0)
    bad_24h = _bad_alert_count(24.0)

    overall = "OK"
    reasons: list[str] = []
    if pause_entries is True:
        overall = "危险"
        reasons.append("pause_entries=true")
    if recon_sev and recon_sev != "OK":
        overall = "危险"
        reasons.append(f"recon_severity={recon_sev}")
    if risk_mode and risk_mode not in {"NORMAL"}:
        if overall == "OK":
            overall = "需要关注"
        reasons.append(f"risk_mode={risk_mode}")
    if snap_age_sec is None:
        overall = "危险"
        reasons.append("missing_snapshot")
    elif snap_age_sec > 180:
        if overall == "OK":
            overall = "需要关注"
        reasons.append(f"snapshot_age_sec={snap_age_sec}")
    if bad_2h > 0:
        if overall == "OK":
            overall = "需要关注"
        reasons.append(f"bad_alerts_2h={bad_2h}")

    detail = {
        "mode": mode or None,
        "pause_entries": pause_entries,
        "recon_severity": recon_sev or None,
        "risk_mode": risk_mode or None,
        "snapshot_age_sec": snap_age_sec,
        "bad_alerts_2h": bad_2h,
        "bad_alerts_24h": bad_24h,
    }
    return overall, reasons, detail


def _should_run(now_ms: int) -> tuple[bool, dict | None]:
    min_interval_sec = int(float(os.environ.get("AUTO_REMEDIATE_MIN_INTERVAL_SEC", "1800") or 1800))
    p = _state_root() / "auto_remediate_state.json"
    st = _load_json(p)
    if not isinstance(st, dict):
        return True, None
    last_ms = _safe_int(st.get("last_run_ts_ms"), 0)
    if last_ms > 0 and (now_ms - last_ms) < (min_interval_sec * 1000):
        return False, st
    return True, st


def _write_state(now_ms: int, overall: str, reasons: list[str], detail: dict):
    payload = {
        "ts_ms": now_ms,
        "last_run_ts_ms": now_ms,
        "overall": overall,
        "reasons": reasons,
        "detail": detail,
    }
    try:
        st = _state_root()
        st.mkdir(parents=True, exist_ok=True)
        (st / "auto_remediate_state.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    try:
        out = _output_root()
        out.mkdir(parents=True, exist_ok=True)
        (out / "auto_remediate_state.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _run_smoke(profile: str) -> int:
    exe = sys.executable
    argv = [exe, "-m", "tools.preflight_gate", "--m6-cfg", "configs/m6_acceptance_smoke.json", "--profile", profile, "--keep-pause"]
    env = dict(os.environ)
    env["OUTPUT_DIR"] = str(_output_root())
    p = subprocess.run(argv, env=env)
    return int(p.returncode)


def _pause(on: bool) -> None:
    exe = sys.executable
    env = dict(os.environ)
    env["OUTPUT_DIR"] = str(_output_root())
    env["OPS_PAUSE_REASON"] = "auto_remediate" if on else "auto_remediate_unpause"
    subprocess.run([exe, "-m", "tools.ops_pause", "on" if on else "off"], env=env)


def main():
    now_ms = int(time.time() * 1000)
    ok_run, prev = _should_run(now_ms)
    if not ok_run:
        _append_alert("auto_remediate_skip", "OK", "rate_limited", prev=prev)
        return

    profile = str(os.environ.get("AUTO_REMEDIATE_PROFILE", "") or "").strip() or "smoke"
    overall, reasons, detail = _compute_overall(now_ms)
    detail_start = dict(detail)
    detail_start["stage"] = "start"
    _write_state(now_ms, overall, reasons, detail_start)

    action = "none"
    rc = 0
    paused_by_me = False
    if overall == "需要关注":
        action = "smoke"
        rc = _run_smoke(profile)
    elif overall == "危险":
        action = "pause_and_smoke"
        already_paused = bool(detail.get("pause_entries") is True)
        if not already_paused:
            _pause(True)
            paused_by_me = True
        rc = _run_smoke(profile)
        if rc == 0 and paused_by_me:
            now2_ms = int(time.time() * 1000)
            overall2, reasons2, detail2 = _compute_overall(now2_ms)
            ok_to_unpause = (
                bool(detail2.get("pause_entries") is True)
                and str(detail2.get("recon_severity") or "").upper() == "OK"
                and str(detail2.get("risk_mode") or "").upper() in {"", "NORMAL", "ONLY_REDUCE"}
                and (detail2.get("snapshot_age_sec") is not None)
                and int(detail2.get("snapshot_age_sec") or 10**9) <= 60
                and int(detail2.get("bad_alerts_2h") or 0) == 0
            )
            if ok_to_unpause:
                _pause(False)
                _append_alert("auto_remediate_unpause", "PASS", "auto_unpause_after_smoke", detail=detail2, reasons=reasons2)

    status = "PASS" if rc == 0 else ("SKIP" if action == "none" else "FAIL")
    _append_alert(
        "auto_remediate",
        status,
        None,
        overall=overall,
        action=action,
        reasons=reasons,
        detail=detail,
        exit_code=rc,
        profile=profile,
    )
    now2_ms = int(time.time() * 1000)
    overall2, reasons2, detail2 = _compute_overall(now2_ms)
    detail2_end = dict(detail2)
    detail2_end["stage"] = "end"
    detail2_end["action"] = action
    detail2_end["exit_code"] = rc
    detail2_end["status"] = status
    _write_state(now2_ms, overall2, reasons2, detail2_end)
    raise SystemExit(0 if rc == 0 else 2)


if __name__ == "__main__":
    main()
