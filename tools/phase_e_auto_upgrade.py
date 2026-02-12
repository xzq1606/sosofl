from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path


ALLOWED_UPGRADES = {
    "rollout_2k": "rollout_5k",
    "rollout_5k": "rollout_15k",
    "rollout_15k": "rollout_25k",
}

LEVEL_TARGETS = {
    "rollout_2k": {"risk_policy_path": "configs/risk_policies/risk_policy_rollout_2k.json", "max_total_notional": 2000},
    "rollout_5k": {"risk_policy_path": "configs/risk_policies/risk_policy_rollout_5k.json", "max_total_notional": 5000},
    "rollout_15k": {"risk_policy_path": "configs/risk_policies/risk_policy_rollout_15k.json", "max_total_notional": 15000},
    "rollout_25k": {"risk_policy_path": "configs/risk_policies/risk_policy_rollout_25k.json", "max_total_notional": 25000},
}

DEFAULT_MIN_SOAK_SEC = {
    "rollout_100": 6 * 3600,
    "rollout_300": 6 * 3600,
    "rollout_800": 12 * 3600,
    "rollout_1k": 12 * 3600,
    "rollout_2k": 6 * 3600,
    "rollout_5k": 24 * 3600,
    "rollout_15k": 24 * 3600,
}

DEFAULT_MIN_PNL_DAYS = {
    "rollout_100": 0,
    "rollout_300": 0,
    "rollout_800": 0,
    "rollout_1k": 0,
    "rollout_2k": 0,
    "rollout_5k": 3,
    "rollout_15k": 3,
}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _output_dir() -> Path:
    p = str(os.environ.get("OUTPUT_DIR", "") or "").strip()
    if p:
        return Path(p)
    return Path("/var/lib/quant-sosofl/phase_e_current")


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _load_json(path: Path) -> tuple[dict, bool]:
    if not path.exists():
        return {}, False
    try:
        obj = json.loads(_read_text(path))
    except Exception:
        return {}, True
    return (obj if isinstance(obj, dict) else {}), False


def _decision_bundle_upgrade_block(out_dir: Path) -> tuple[bool, dict]:
    p = out_dir / "decision_bundle.json"
    bundle, corrupt = _load_json(p)
    if not p.exists() or corrupt or not isinstance(bundle, dict) or not bundle:
        return False, {"present": bool(p.exists()), "corrupt": bool(corrupt)}
    decision = str(bundle.get("decision", "") or "").strip().upper()
    action = str(bundle.get("action", "") or "").strip().upper()
    suggested = bundle.get("suggested_actions", []) if isinstance(bundle.get("suggested_actions", []), list) else []
    blockers = []
    for a in suggested:
        if not isinstance(a, dict):
            continue
        act = str(a.get("action", "") or "").strip().upper()
        if act in {"DO_NOT_UPGRADE", "HOLD_UPGRADE"}:
            blockers.append({"action": act, "reason": a.get("reason"), "ref": a.get("ref")})
    blocked = bool(decision in {"NO_GO", "FREEZE"} or action in {"BLOCK", "HOLD"} or blockers)
    return blocked, {
        "present": True,
        "path": p.as_posix(),
        "decision": decision or None,
        "action": action or None,
        "reasons": bundle.get("reasons", []) if isinstance(bundle.get("reasons", []), list) else [],
        "blockers": blockers,
    }


def _load_rollout_ladder(root: Path) -> list[str]:
    cfg, _ = _load_json(root / "configs" / "phase_e_rollout_ladder.json")
    ps = cfg.get("profiles", []) if isinstance(cfg, dict) else []
    out = []
    for p in ps:
        s = str(p or "").strip()
        if s:
            out.append(s)
    return out


def _rollout_base(profile: str) -> str:
    s = str(profile or "").strip()
    if not s.startswith("rollout_"):
        return s
    m = re.match(r"^(rollout_[0-9]+[a-zA-Z]*)", s)
    return str(m.group(1)) if m else s


def _ladder_maps(root: Path) -> tuple[dict[str, str], dict[str, dict], str]:
    ladder = _load_rollout_ladder(root)
    if not ladder:
        return dict(ALLOWED_UPGRADES), dict(LEVEL_TARGETS), "rollout_25k"
    allowed: dict[str, str] = {}
    for i in range(len(ladder) - 1):
        allowed[str(ladder[i])] = str(ladder[i + 1])
    max_level = str(ladder[-1])
    targets: dict[str, dict] = {}
    for p in ladder:
        targets[str(p)] = {"risk_policy_path": f"configs/risk_policies/risk_policy_{str(p)}.json"}
    return allowed, targets, max_level


def _risk_policy_limits_max_total_notional(path: Path) -> int | None:
    obj, _ = _load_json(path)
    limits = obj.get("limits", {}) if isinstance(obj.get("limits", {}), dict) else {}
    try:
        v = int(limits.get("max_total_notional", 0) or 0)
        return v if v > 0 else None
    except Exception:
        return None


def _health_pause_entries(out_dir: Path) -> tuple[bool | None, int | None]:
    health, corrupt = _load_json(out_dir / "healthcheck.json")
    if corrupt or not isinstance(health, dict) or not health:
        return None, None
    pause_entries = health.get("pause_entries", None)
    if pause_entries is None:
        return None, None
    ts_ms = None
    try:
        v = int(health.get("ts_ms") or 0)
        ts_ms = v if v > 0 else None
    except Exception:
        ts_ms = None
    return bool(pause_entries), ts_ms


def _ops_pause_entries(out_dir: Path) -> tuple[bool | None, int | None]:
    st, corrupt = _load_json(out_dir / "ops_state.json")
    if corrupt or not isinstance(st, dict) or not st:
        return None, None
    pause_entries = st.get("pause_entries", None)
    if pause_entries is None:
        return None, None
    ts_ms = None
    try:
        v = int(st.get("ts_ms") or 0)
        ts_ms = v if v > 0 else None
    except Exception:
        ts_ms = None
    return bool(pause_entries), ts_ms


def _last_risk_mode(out_dir: Path) -> tuple[str, int | None]:
    path = out_dir / "risk_events.jsonl"
    events = _load_jsonl(path, limit=5000)
    for ev in reversed(events):
        if not isinstance(ev, dict):
            continue
        mode = str(ev.get("new_mode", "") or "").strip().upper()
        if not mode:
            continue
        ts_ms = None
        try:
            v = int(ev.get("ts_ms") or 0)
            ts_ms = v if v > 0 else None
        except Exception:
            ts_ms = None
        return mode, ts_ms
    return "", None


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _extract_state(obj: dict) -> tuple[dict, list[dict]]:
    if not isinstance(obj, dict):
        return {}, []
    last = obj.get("last", None)
    if not isinstance(last, dict):
        last = obj
    history = obj.get("history", None)
    if not isinstance(history, list):
        history = []
    history_out: list[dict] = []
    for it in history:
        if isinstance(it, dict):
            history_out.append(it)
    if not history_out and isinstance(last, dict) and last:
        history_out = [last]
    return (last if isinstance(last, dict) else {}), history_out


def _event_sig(ev: dict) -> str:
    if not isinstance(ev, dict):
        return ""
    parts = [
        str(ev.get("note", "") or ""),
        str(ev.get("current_profile", "") or ""),
        str(ev.get("next_profile", "") or ""),
        str(ev.get("oldest_gate_ts_ms", "") or ""),
        str(ev.get("newest_gate_ts_ms", "") or ""),
        str(ev.get("consecutive_ok", "") or ""),
    ]
    return "|".join(parts)


def _append_state_event(state_path: Path, event: dict, *, keep: int = 200) -> None:
    state, state_corrupt = _load_json(state_path)
    if state_corrupt:
        state = {}
    last, history = _extract_state(state)
    if _event_sig(last) == _event_sig(event):
        return
    history.append(event if isinstance(event, dict) else {})
    if len(history) > int(keep):
        history = history[-int(keep) :]
    _write_json(state_path, {"schema": 2, "last": event, "history": history})


def _append_alert(out_dir: Path, payload: dict) -> None:
    p = out_dir / "alerts.jsonl"
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        return


def _read_env(path: Path) -> list[str]:
    if not path.exists():
        return []
    try:
        return [ln.rstrip("\n") for ln in _read_text(path).splitlines()]
    except Exception:
        return []


def _write_env(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(("\n".join(lines).rstrip() + "\n"), encoding="utf-8")


def _read_kv(lines: list[str], key: str) -> str:
    k = str(key).strip() + "="
    for ln in lines:
        s = str(ln or "").strip()
        if s.startswith(k):
            return s.split("=", 1)[1].strip()
    return ""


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


def _run_profitability_soft_gate(out_dir: Path, *, days: int, min_sum_net_income: float, require_no_halt: bool) -> dict:
    exe = sys.executable
    argv = [
        exe,
        "-m",
        "tools.phase_e_profitability_soft_gate",
        "--output-dir",
        out_dir.as_posix(),
        "--days",
        str(int(days)),
        "--min-sum-net-income",
        str(float(min_sum_net_income)),
    ]
    if require_no_halt:
        argv.append("--require-no-halt")
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=45, env={**os.environ, "OUTPUT_DIR": out_dir.as_posix()})
        raw = (p.stdout or "").strip()
    except Exception as e:
        return {"status": "ERROR", "ok": False, "error": str(e)[:200]}
    rep_path = out_dir / "phase_e_profitability_soft_gate_report.json"
    try:
        obj, corrupt = _load_json(rep_path)
        if corrupt or not isinstance(obj, dict):
            obj = {}
    except Exception:
        obj = {}
    if not isinstance(obj, dict):
        obj = {}
    obj.setdefault("stdout_tail", raw[-1200:])
    obj.setdefault("report_path", rep_path.as_posix())
    return obj


def _rollout_profile_consistency_eval(root: Path, out_dir: Path, profiles: list[str]) -> dict:
    ps = [str(p or "").strip() for p in profiles if str(p or "").strip()]
    if not ps:
        return {"ok": True, "profiles": []}
    argv = [
        sys.executable,
        "-m",
        "tools.rollout_profile_consistency_check",
        "--root",
        root.as_posix(),
        "--output-dir",
        out_dir.as_posix(),
        "--profiles",
        ",".join(ps),
    ]
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30)
        rc = int(p.returncode)
        out = (p.stdout or "").strip()
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}
    rep_path = out_dir / "rollout_profile_consistency_report.json"
    rep, corrupt = _load_json(rep_path)
    if corrupt or not isinstance(rep, dict):
        rep = {}
    rep.setdefault("stdout_tail", out[-1200:])
    rep.setdefault("returncode", rc)
    return rep if rep else {"ok": rc == 0, "returncode": rc, "stdout_tail": out[-1200:]}


def _parse_dir_ts_ms(name: str) -> int | None:
    s = str(name or "").strip()
    if len(s) < 15 or "_" not in s:
        return None
    prefix = s[:15]
    try:
        t = time.strptime(prefix, "%Y%m%d_%H%M%S")
    except Exception:
        return None
    return int(time.mktime(t) * 1000)


def _gate_ts_ms(rep: dict, run_dir_name: str) -> int | None:
    try:
        ts = int(rep.get("ts_ms") or 0)
    except Exception:
        ts = 0
    if ts > 0:
        return ts
    return _parse_dir_ts_ms(run_dir_name)


def _load_jsonl(path: Path, limit: int = 200000) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return []
    if len(lines) > limit:
        lines = lines[-limit:]
    out: list[dict] = []
    for ln in lines:
        s = (ln or "").strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _window_cutoff_ms(hours: float) -> int:
    return int(time.time() * 1000) - int(float(hours) * 3600 * 1000)


def _error_budget_eval(out_dir: Path, root: Path) -> dict:
    cfg_path = root / "configs" / "phase_e_error_budget_policy.json"
    rep_path = out_dir / "error_budget_report.json"

    rep, rep_corrupt = _load_json(rep_path)
    if rep_corrupt:
        rep = {}
    ts_ms = 0
    try:
        ts_ms = int(rep.get("ts_ms") or 0) if isinstance(rep, dict) else 0
    except Exception:
        ts_ms = 0
    fresh = (ts_ms > 0) and (abs(_now_ms() - int(ts_ms)) <= 15 * 60 * 1000)

    if not (isinstance(rep, dict) and rep and fresh):
        try:
            from tools.error_budget_report import build_report
        except Exception:
            from error_budget_report import build_report

        rep = build_report(str(out_dir), str(cfg_path))
        _write_json(rep_path, rep if isinstance(rep, dict) else {})

    ok = bool(rep.get("budget_ok", False)) and (not bool(rep.get("freeze_change", False)))
    reasons = []
    for r in rep.get("freeze_reasons", []) if isinstance(rep.get("freeze_reasons", []), list) else []:
        s = str(r or "").strip()
        if s:
            reasons.append(s)
    return {
        "ok": bool(ok),
        "reasons": reasons,
        "report_path": rep_path.as_posix(),
        "cfg_path": cfg_path.as_posix(),
        "budget_ok": bool(rep.get("budget_ok", False)),
        "freeze_change": bool(rep.get("freeze_change", False)),
        "budget_window_hours": rep.get("budget_window_hours", None),
    }

def _pipeline_eval(out_dir: Path) -> dict:
    rep_path = out_dir / "pipeline_report.json"
    rep, corrupt = _load_json(rep_path)
    if corrupt:
        rep = {}
    ts_ms = 0
    try:
        ts_ms = int(rep.get("ts_ms") or 0) if isinstance(rep, dict) else 0
    except Exception:
        ts_ms = 0
    max_age_sec = _to_int(os.environ.get("PHASEE_AUTO_UPGRADE_PIPELINE_MAX_AGE_SEC", "1800"), 1800)
    fresh = (ts_ms > 0) and (abs(_now_ms() - int(ts_ms)) <= int(max_age_sec) * 1000)
    ok = bool(rep.get("ok", False)) and bool(fresh)
    reasons = rep.get("reasons", []) if isinstance(rep.get("reasons", []), list) else []
    return {
        "ok": bool(ok),
        "reasons": [str(x) for x in reasons[:20] if str(x or "").strip()],
        "report_path": rep_path.as_posix(),
        "ts_ms": ts_ms or None,
        "age_sec": (float(abs(_now_ms() - int(ts_ms))) / 1000.0) if ts_ms > 0 else None,
    }


def _m14_eval(out_dir: Path) -> dict:
    rep_path = out_dir / "m14_profitability_report.json"
    rep, corrupt = _load_json(rep_path)
    if corrupt:
        rep = {}
    ts_ms = 0
    try:
        ts_ms = int(rep.get("ts_ms") or 0) if isinstance(rep, dict) else 0
    except Exception:
        ts_ms = 0
    max_age_sec = _to_int(os.environ.get("PHASEE_AUTO_UPGRADE_M14_MAX_AGE_SEC", "172800"), 172800)
    fresh = (ts_ms > 0) and (abs(_now_ms() - int(ts_ms)) <= int(max_age_sec) * 1000)
    ok = bool(rep.get("ok", False)) and bool(fresh)
    reasons = rep.get("reasons", []) if isinstance(rep.get("reasons", []), list) else []
    return {
        "ok": bool(ok),
        "status": str(rep.get("status", "") or "").strip() if isinstance(rep, dict) else "",
        "reasons": [str(x) for x in reasons[:20] if str(x or "").strip()],
        "report_path": rep_path.as_posix(),
        "ts_ms": ts_ms or None,
        "age_sec": (float(abs(_now_ms() - int(ts_ms))) / 1000.0) if ts_ms > 0 else None,
        "max_age_sec": int(max_age_sec),
    }


def _capital_readiness_eval(out_dir: Path) -> dict:
    rep_path = out_dir / "capital_readiness_report.json"
    rep, corrupt = _load_json(rep_path)
    if corrupt:
        rep = {}
    ts_ms = 0
    try:
        ts_ms = int(rep.get("ts_ms") or 0) if isinstance(rep, dict) else 0
    except Exception:
        ts_ms = 0
    max_age_sec = _to_int(os.environ.get("PHASEE_AUTO_UPGRADE_CAPITAL_MAX_AGE_SEC", "1800"), 1800)
    fresh = (ts_ms > 0) and (abs(_now_ms() - int(ts_ms)) <= int(max_age_sec) * 1000)
    decision = str(rep.get("decision", "") or "").strip().upper() if isinstance(rep, dict) else ""
    allow_raw = str(os.environ.get("PHASEE_AUTO_UPGRADE_CAPITAL_ALLOW_SET", "ALLOW_TINY,ALLOW_SMALL") or "")
    allow_set = {x.strip().upper() for x in allow_raw.split(",") if x.strip()}
    ok = bool(fresh) and bool(decision) and (decision in allow_set)
    reasons = rep.get("reasons", []) if isinstance(rep.get("reasons", []), list) else []
    return {
        "ok": bool(ok),
        "decision": decision or None,
        "reasons": [str(x) for x in reasons[:20] if str(x or "").strip()],
        "report_path": rep_path.as_posix(),
        "ts_ms": ts_ms or None,
        "age_sec": (float(abs(_now_ms() - int(ts_ms))) / 1000.0) if ts_ms > 0 else None,
        "allow_set": sorted(list(allow_set)),
    }

def _execute_plan_result_eval(out_dir: Path) -> dict:
    rep_path = out_dir / "execute_plan_result.json"
    rep, corrupt = _load_json(rep_path)
    if corrupt or not isinstance(rep, dict) or not rep:
        return {"ok": False, "reasons": ["missing_or_corrupt_execute_plan_result"], "report_path": rep_path.as_posix(), "ts_ms": None}
    ts_ms = 0
    try:
        ts_ms = int(rep.get("ts_ms") or 0)
    except Exception:
        ts_ms = 0
    max_age_sec = _to_int(os.environ.get("PHASEE_AUTO_UPGRADE_EXECUTE_PLAN_MAX_AGE_SEC", "86400"), 86400)
    age_ok = (ts_ms > 0) and (abs(_now_ms() - int(ts_ms)) <= int(max_age_sec) * 1000) and (int(ts_ms) <= _now_ms() + 120_000)
    dry_run = bool(rep.get("dry_run", True))
    ok = bool(age_ok and (not dry_run))
    reasons: list[str] = []
    if not age_ok:
        reasons.append("stale_execute_plan_result")
    if dry_run:
        reasons.append("execute_plan_dry_run_true")
    return {
        "ok": bool(ok),
        "reasons": reasons,
        "report_path": rep_path.as_posix(),
        "ts_ms": int(ts_ms) if ts_ms > 0 else None,
        "age_sec": (float(abs(_now_ms() - int(ts_ms))) / 1000.0) if ts_ms > 0 else None,
        "max_age_sec": int(max_age_sec),
        "dry_run": bool(dry_run),
        "plan_path": rep.get("plan_path", None),
        "run_id": rep.get("run_id", None),
    }

def _m16_phase_e_upgrade_gate_eval(out_dir: Path) -> dict:
    rep_path = out_dir / "m16_phase_e_upgrade_report.json"
    rep, corrupt = _load_json(rep_path)
    if corrupt or not isinstance(rep, dict) or not rep:
        return {"ok": False, "reasons": ["missing_or_corrupt_m16_upgrade_report"], "report_path": rep_path.as_posix(), "ts_ms": None}
    ts_ms = 0
    try:
        ts_ms = int(rep.get("ts_ms") or 0)
    except Exception:
        ts_ms = 0
    max_age_sec = _to_int(os.environ.get("PHASEE_AUTO_UPGRADE_M16_MAX_AGE_SEC", "172800"), 172800)
    fresh = (ts_ms > 0) and (abs(_now_ms() - int(ts_ms)) <= int(max_age_sec) * 1000) and (int(ts_ms) <= _now_ms() + 120_000)
    ok = bool(rep.get("ok", False)) and bool(fresh)
    reasons = rep.get("reasons", []) if isinstance(rep.get("reasons", []), list) else []
    return {
        "ok": bool(ok),
        "reasons": [str(x) for x in reasons[:20] if str(x or "").strip()],
        "report_path": rep_path.as_posix(),
        "ts_ms": int(ts_ms) if ts_ms > 0 else None,
        "age_sec": (float(abs(_now_ms() - int(ts_ms))) / 1000.0) if ts_ms > 0 else None,
        "max_age_sec": int(max_age_sec),
        "date": rep.get("date", None),
        "profile": rep.get("profile", None),
    }


def _consecutive_ok_profile_meta(out_dir: Path, profile: str, *, max_age_sec: int) -> tuple[int, int | None, int | None]:
    base = out_dir / "acceptance_runs"
    if not base.exists():
        return 0, None, None
    required_steps_raw = ""
    p = str(profile or "").strip()
    if p:
        key_profile = "PHASEE_AUTO_UPGRADE_REQUIRE_GATE_STEPS_" + p.upper().replace("-", "_")
        required_steps_raw = str(os.environ.get(key_profile, "") or "").strip()
    if not required_steps_raw:
        required_steps_raw = str(os.environ.get("PHASEE_AUTO_UPGRADE_REQUIRE_GATE_STEPS", "m21_official_alignment_gate,m22_short_only_invariant_gate") or "").strip()
    required_steps = {x.strip() for x in required_steps_raw.split(",") if x.strip()}
    if any(str(x).strip().upper() in {"0", "OFF", "DISABLE", "DISABLED", "NONE"} for x in required_steps):
        required_steps = set()
    runs = sorted([p for p in base.iterdir() if p.is_dir()], key=lambda x: x.name, reverse=True)
    cnt = 0
    newest_ts = None
    oldest_ts = None
    for r in runs[:400]:
        rep_path = r / "production_gate_report.json"
        if not rep_path.exists():
            continue
        rep, _ = _load_json(rep_path)
        if not bool(rep.get("ok", False)):
            break
        if str(rep.get("profile", "") or "").strip() != str(profile).strip():
            break
        failed = rep.get("failed", [])
        if isinstance(failed, list) and failed:
            break
        if required_steps:
            steps = rep.get("steps", [])
            if not isinstance(steps, list) or not steps:
                break
            ok_steps = {str(s.get("name", "") or "").strip() for s in steps if isinstance(s, dict) and bool(s.get("ok", False))}
            if not required_steps.issubset(ok_steps):
                break
        ts = _gate_ts_ms(rep, r.name)
        if ts is not None:
            newest_ts = int(ts) if newest_ts is None else max(int(newest_ts), int(ts))
            oldest_ts = int(ts) if oldest_ts is None else min(int(oldest_ts), int(ts))
        cnt += 1
    if cnt <= 0 or newest_ts is None or oldest_ts is None:
        return 0, None, None
    now_ms = _now_ms()
    if (now_ms - int(oldest_ts)) > int(max_age_sec) * 1000:
        return 0, int(oldest_ts), int(newest_ts)
    if int(newest_ts) > (now_ms + 120_000):
        return 0, int(oldest_ts), int(newest_ts)
    return int(cnt), int(oldest_ts), int(newest_ts)


def _to_int(v: object, default: int = 0) -> int:
    try:
        return int(str(v).strip())
    except Exception:
        return int(default)

def _is_yes(v: object) -> bool:
    s = str(v or "").strip().lower()
    return s in {"1", "true", "yes", "y", "on"}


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

def _min_soak_meta(profile: str) -> dict:
    p = str(profile or "").strip()
    default_sec = int(DEFAULT_MIN_SOAK_SEC.get(p, 0))
    key_profile = "PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC_" + p.upper().replace("-", "_")
    env_profile_raw = os.environ.get(key_profile, None)
    env_global_raw = os.environ.get("PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC", None)
    configured_sec = None
    configured_from = "default"
    if env_profile_raw is not None and str(env_profile_raw).strip() != "":
        configured_sec = int(_to_int(env_profile_raw, 0))
        configured_from = key_profile
    elif env_global_raw is not None and str(env_global_raw).strip() != "":
        configured_sec = int(_to_int(env_global_raw, 0))
        configured_from = "PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC"
    else:
        configured_sec = int(default_sec)
        configured_from = "default"

    allow_key_profile = "PHASEE_AUTO_UPGRADE_ALLOW_MIN_SOAK_LOWER_" + p.upper().replace("-", "_")
    allow_lower = _is_yes(os.environ.get(allow_key_profile, "")) or _is_yes(os.environ.get("PHASEE_AUTO_UPGRADE_ALLOW_MIN_SOAK_LOWER", ""))
    effective_sec = int(configured_sec) if allow_lower else int(max(int(default_sec), int(configured_sec)))
    return {
        "min_soak_sec_default": int(default_sec),
        "min_soak_sec_configured": int(configured_sec),
        "min_soak_sec": int(effective_sec),
        "min_soak_sec_from": str(configured_from),
        "min_soak_allow_lower": bool(allow_lower),
    }


def _get_min_soak_sec(profile: str) -> int:
    return int((_min_soak_meta(profile) or {}).get("min_soak_sec", 0))


def _get_min_pnl_days(profile: str) -> int:
    p = str(profile or "").strip()
    if not p:
        return 0
    key_profile = "PHASEE_AUTO_UPGRADE_MIN_PNL_DAYS_" + p.upper().replace("-", "_")
    v = _to_int(os.environ.get(key_profile, ""), -1)
    if v >= 0:
        return int(v)
    v2 = _to_int(os.environ.get("PHASEE_AUTO_UPGRADE_MIN_PNL_DAYS", ""), -1)
    if v2 >= 0:
        return int(v2)
    return int(DEFAULT_MIN_PNL_DAYS.get(p, 0))


def _get_min_sum_net_income(profile: str) -> float:
    p = str(profile or "").strip()
    key_profile = "PHASEE_AUTO_UPGRADE_MIN_SUM_NET_INCOME_" + p.upper().replace("-", "_") if p else ""
    raw_profile = str(os.environ.get(key_profile, "") or "").strip() if key_profile else ""
    raw_global = str(os.environ.get("PHASEE_AUTO_UPGRADE_MIN_SUM_NET_INCOME", "") or "").strip()
    raw = raw_profile or raw_global
    if not raw:
        return 0.0
    try:
        return float(raw)
    except Exception:
        return 0.0


def _read_live_pnl_daily(out_dir: Path) -> list[dict]:
    p = out_dir / "live_pnl_daily.csv"
    if not p.exists():
        return []
    try:
        import csv

        rows = list(csv.DictReader(_read_text(p).splitlines()))
        return [r for r in rows if isinstance(r, dict)]
    except Exception:
        return []


def _pnl_days_ok(out_dir: Path, *, min_days: int, min_sum_net_income: float) -> tuple[bool, dict]:
    rows = _read_live_pnl_daily(out_dir)
    days: list[str] = []
    sum_net = 0.0
    for r in reversed(rows):
        d = str(r.get("date", "") or "").strip()
        if not d or d in days:
            continue
        days.append(d)
        try:
            sum_net += float(str(r.get("net_income", "0") or "0").strip() or "0")
        except Exception:
            sum_net += 0.0
        if len(days) >= int(min_days):
            break
    days_covered = int(len(days))
    ok = True
    if int(min_days) > 0 and days_covered < int(min_days):
        ok = False
    if ok and float(min_sum_net_income) > -1e18 and days_covered >= int(min_days) and sum_net < float(min_sum_net_income):
        ok = False
    return ok, {"days_covered": days_covered, "sum_net_income": float(sum_net), "last_days": list(reversed(days))}


def _read_gate_profile_from_override(path: Path) -> str:
    text = _read_text(path)
    for ln in text.splitlines():
        s = (ln or "").strip()
        if not s.startswith("Environment="):
            continue
        s = s.split("Environment=", 1)[1].strip()
        if s.startswith("PHASEE_PRODUCTION_GATE_PROFILE="):
            return s.split("=", 1)[1].strip()
    return ""


def _write_gate_override(path: Path, profile: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[Service]\nEnvironment=PHASEE_PRODUCTION_GATE_PROFILE=" + str(profile).strip() + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--current-profile", default="")
    ap.add_argument("--required-consecutive", type=int, default=8)
    ap.add_argument("--max-age-sec", type=int, default=3 * 3600)
    ap.add_argument("--env-path", default="/etc/quant-sosofl/env.phase_e")
    ap.add_argument("--gate-override-path", default="/etc/systemd/system/quant-sosofl-phasee-production-gate.service.d/override.conf")
    ap.add_argument("--executor-service", default="quant-sosofl-phasee-executor-loop.service")
    ap.add_argument("--production-gate-timer", default="quant-sosofl-phasee-production-gate.timer")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    out_dir = _output_dir()
    env_path = Path(str(args.env_path))
    gate_override = Path(str(args.gate_override_path))

    current_profile = str(args.current_profile or "").strip()
    if not current_profile:
        current_profile = _read_gate_profile_from_override(gate_override) or str(os.environ.get("PHASEE_PRODUCTION_GATE_PROFILE", "") or "").strip()
    if not current_profile:
        _append_alert(
            out_dir,
            {"ts_ms": _now_ms(), "kind": "phase_e_auto_upgrade", "severity": "WARNING", "status": "FAIL", "note": "missing_current_profile"},
        )
        return 2

    root = _repo_root()
    allowed_upgrades, level_targets, max_level = _ladder_maps(root)

    effective_profile = current_profile
    if effective_profile != max_level and effective_profile not in allowed_upgrades:
        base = _rollout_base(effective_profile)
        if base:
            effective_profile = base

    if effective_profile == max_level or effective_profile not in allowed_upgrades:
        _append_alert(
            out_dir,
            {
                "ts_ms": _now_ms(),
                "kind": "phase_e_auto_upgrade",
                "severity": "INFO",
                "status": "PASS",
                "note": "already_at_max_level",
                "current_profile": current_profile,
                "effective_profile": effective_profile,
                "max_level": max_level,
            },
        )
        return 0

    next_profile = allowed_upgrades[effective_profile]
    if next_profile not in level_targets:
        _append_alert(
            out_dir,
            {
                "ts_ms": _now_ms(),
                "kind": "phase_e_auto_upgrade",
                "severity": "CRITICAL",
                "status": "FAIL",
                "note": "missing_level_targets",
                "current_profile": current_profile,
                "next_profile": next_profile,
            },
        )
        return 2

    risk_policy_rel = str(level_targets[next_profile]["risk_policy_path"])
    profile_rel = "configs/profiles/" + str(next_profile) + ".json"
    risk_policy_path = root / risk_policy_rel
    profile_path = root / profile_rel
    if not risk_policy_path.exists() or not profile_path.exists():
        _append_alert(
            out_dir,
            {
                "ts_ms": _now_ms(),
                "kind": "phase_e_auto_upgrade",
                "severity": "CRITICAL",
                "status": "FAIL",
                "note": "missing_target_config",
                "current_profile": current_profile,
                "next_profile": next_profile,
                "risk_policy_path": risk_policy_path.as_posix(),
                "profile_path": profile_path.as_posix(),
            },
        )
        return 2

    state_path = out_dir / "phase_e_auto_upgrade_state.json"
    state_raw, state_corrupt = _load_json(state_path)
    if state_corrupt:
        _append_alert(
            out_dir,
            {"ts_ms": _now_ms(), "kind": "phase_e_auto_upgrade", "severity": "WARNING", "status": "PASS", "note": "state_corrupt"},
        )
        state_raw = {}
    if not state_corrupt and isinstance(state_raw, dict) and state_raw and int(state_raw.get("schema", 0) or 0) != 2:
        last0, hist0 = _extract_state(state_raw)
        if last0:
            _write_json(state_path, {"schema": 2, "last": last0, "history": hist0})
            state_raw = {"schema": 2, "last": last0, "history": hist0}
    state_last, _ = _extract_state(state_raw)
    if (
        str(state_last.get("status", "") or "").upper() == "PASS"
        and str(state_last.get("current_profile", "") or "") == current_profile
        and str(state_last.get("next_profile", "") or "") == next_profile
    ):
        return 0

    blocked, block_meta = _decision_bundle_upgrade_block(out_dir)
    if blocked:
        payload = {
            "ts_ms": _now_ms(),
            "status": "PASS",
            "note": "blocked_decision_bundle",
            "current_profile": current_profile,
            "next_profile": next_profile,
            "required_consecutive": int(args.required_consecutive),
            "max_age_sec": int(args.max_age_sec),
            "decision_bundle": block_meta,
            **_min_soak_meta(current_profile),
        }
        _append_state_event(state_path, payload)
        _append_alert(out_dir, {"ts_ms": _now_ms(), "kind": "phase_e_auto_upgrade", "severity": "INFO", **payload})
        return 0

    cnt, oldest_ts, newest_ts = _consecutive_ok_profile_meta(out_dir, current_profile, max_age_sec=int(args.max_age_sec))
    if cnt < int(args.required_consecutive):
        return 0
    if oldest_ts is None or newest_ts is None:
        return 0

    health_pause, health_ts = _health_pause_entries(out_dir)
    ops_pause, ops_ts = _ops_pause_entries(out_dir)
    last_risk_mode, last_risk_ts = _last_risk_mode(out_dir)
    paused = bool(health_pause is True or ops_pause is True)
    if paused or (last_risk_mode and last_risk_mode != "NORMAL"):
        payload = {
            "ts_ms": _now_ms(),
            "status": "PASS",
            "note": "blocked_paused_or_only_reduce",
            "current_profile": current_profile,
            "next_profile": next_profile,
            "required_consecutive": int(args.required_consecutive),
            "consecutive_ok": int(cnt),
            "oldest_gate_ts_ms": oldest_ts,
            "newest_gate_ts_ms": newest_ts,
            "pause_entries": bool(paused),
            "health_pause_entries": health_pause,
            "health_ts_ms": health_ts,
            "ops_pause_entries": ops_pause,
            "ops_ts_ms": ops_ts,
            "last_risk_mode": last_risk_mode or None,
            "last_risk_ts_ms": last_risk_ts,
            **_min_soak_meta(current_profile),
        }
        _append_state_event(state_path, payload)
        _append_alert(out_dir, {"ts_ms": _now_ms(), "kind": "phase_e_auto_upgrade", "severity": "INFO", **payload})
        return 0

    min_soak_meta = _min_soak_meta(current_profile)
    min_soak_sec = int(min_soak_meta.get("min_soak_sec", 0) or 0)
    if int(min_soak_sec) > 0 and (int(newest_ts) - int(oldest_ts)) < int(min_soak_sec) * 1000:
        _append_state_event(
            state_path,
            {
                "ts_ms": _now_ms(),
                "status": "PASS",
                "note": "blocked_min_soak",
                "current_profile": current_profile,
                "next_profile": next_profile,
                "required_consecutive": int(args.required_consecutive),
                "consecutive_ok": int(cnt),
                "oldest_gate_ts_ms": oldest_ts,
                "newest_gate_ts_ms": newest_ts,
                **min_soak_meta,
            },
        )
        _append_alert(
            out_dir,
            {
                "ts_ms": _now_ms(),
                "kind": "phase_e_auto_upgrade",
                "severity": "INFO",
                "status": "PASS",
                "note": "blocked_min_soak",
                "current_profile": current_profile,
                "next_profile": next_profile,
                "required_consecutive": int(args.required_consecutive),
                "consecutive_ok": int(cnt),
                "oldest_gate_ts_ms": oldest_ts,
                "newest_gate_ts_ms": newest_ts,
                **min_soak_meta,
            },
        )
        return 0

    budget = _error_budget_eval(out_dir, root)
    if not bool(budget.get("ok", False)):
        _append_state_event(
            state_path,
            {
                "ts_ms": _now_ms(),
                "status": "PASS",
                "note": "blocked_error_budget",
                "current_profile": current_profile,
                "next_profile": next_profile,
                "required_consecutive": int(args.required_consecutive),
                "consecutive_ok": int(cnt),
                "oldest_gate_ts_ms": oldest_ts,
                "newest_gate_ts_ms": newest_ts,
                "error_budget": budget,
                **min_soak_meta,
            },
        )
        _append_alert(
            out_dir,
            {
                "ts_ms": _now_ms(),
                "kind": "phase_e_auto_upgrade",
                "severity": "INFO",
                "status": "PASS",
                "note": "blocked_error_budget",
                "current_profile": current_profile,
                "next_profile": next_profile,
                "required_consecutive": int(args.required_consecutive),
                "consecutive_ok": int(cnt),
                "oldest_gate_ts_ms": oldest_ts,
                "newest_gate_ts_ms": newest_ts,
                "error_budget": budget,
                **min_soak_meta,
            },
        )
        return 0

    if _is_yes(os.environ.get("PHASEE_AUTO_UPGRADE_REQUIRE_REAL_EXECUTION", "1")):
        exe_rep = _execute_plan_result_eval(out_dir)
        if not bool(exe_rep.get("ok", False)):
            _append_state_event(
                state_path,
                {
                    "ts_ms": _now_ms(),
                    "status": "PASS",
                    "note": "blocked_real_execution",
                    "current_profile": current_profile,
                    "next_profile": next_profile,
                    "required_consecutive": int(args.required_consecutive),
                    "consecutive_ok": int(cnt),
                    "oldest_gate_ts_ms": oldest_ts,
                    "newest_gate_ts_ms": newest_ts,
                    "execute_plan_result": exe_rep,
                    "error_budget": budget,
                    **min_soak_meta,
                },
            )
            _append_alert(
                out_dir,
                {
                    "ts_ms": _now_ms(),
                    "kind": "phase_e_auto_upgrade",
                    "severity": "INFO",
                    "status": "PASS",
                    "note": "blocked_real_execution",
                    "current_profile": current_profile,
                    "next_profile": next_profile,
                    "required_consecutive": int(args.required_consecutive),
                    "consecutive_ok": int(cnt),
                    "oldest_gate_ts_ms": oldest_ts,
                    "newest_gate_ts_ms": newest_ts,
                    "execute_plan_result": exe_rep,
                    "error_budget": budget,
                    **min_soak_meta,
                },
            )
            return 0

    if _is_yes(os.environ.get("PHASEE_AUTO_UPGRADE_REQUIRE_M16_UPGRADE_GATE_OK", "1")):
        m16 = _m16_phase_e_upgrade_gate_eval(out_dir)
        if not bool(m16.get("ok", False)):
            _append_state_event(
                state_path,
                {
                    "ts_ms": _now_ms(),
                    "status": "PASS",
                    "note": "blocked_m16_upgrade_gate",
                    "current_profile": current_profile,
                    "next_profile": next_profile,
                    "required_consecutive": int(args.required_consecutive),
                    "consecutive_ok": int(cnt),
                    "oldest_gate_ts_ms": oldest_ts,
                    "newest_gate_ts_ms": newest_ts,
                    "m16_phase_e_upgrade_gate": m16,
                    "error_budget": budget,
                    **min_soak_meta,
                },
            )
            _append_alert(
                out_dir,
                {
                    "ts_ms": _now_ms(),
                    "kind": "phase_e_auto_upgrade",
                    "severity": "INFO",
                    "status": "PASS",
                    "note": "blocked_m16_upgrade_gate",
                    "current_profile": current_profile,
                    "next_profile": next_profile,
                    "required_consecutive": int(args.required_consecutive),
                    "consecutive_ok": int(cnt),
                    "oldest_gate_ts_ms": oldest_ts,
                    "newest_gate_ts_ms": newest_ts,
                    "m16_phase_e_upgrade_gate": m16,
                    "error_budget": budget,
                    **min_soak_meta,
                },
            )
            return 0

    if _is_yes(os.environ.get("PHASEE_AUTO_UPGRADE_REQUIRE_CAPITAL_OK", "1")):
        cap = _capital_readiness_eval(out_dir)
        if not bool(cap.get("ok", False)):
            _append_state_event(
                state_path,
                {
                    "ts_ms": _now_ms(),
                    "status": "PASS",
                    "note": "blocked_capital_readiness",
                    "current_profile": current_profile,
                    "next_profile": next_profile,
                    "required_consecutive": int(args.required_consecutive),
                    "consecutive_ok": int(cnt),
                    "oldest_gate_ts_ms": oldest_ts,
                    "newest_gate_ts_ms": newest_ts,
                    "capital_readiness": cap,
                    "error_budget": budget,
                    **min_soak_meta,
                },
            )
            _append_alert(
                out_dir,
                {
                    "ts_ms": _now_ms(),
                    "kind": "phase_e_auto_upgrade",
                    "severity": "INFO",
                    "status": "PASS",
                    "note": "blocked_capital_readiness",
                    "current_profile": current_profile,
                    "next_profile": next_profile,
                    "required_consecutive": int(args.required_consecutive),
                    "consecutive_ok": int(cnt),
                    "oldest_gate_ts_ms": oldest_ts,
                    "newest_gate_ts_ms": newest_ts,
                    "capital_readiness": cap,
                    "error_budget": budget,
                    **min_soak_meta,
                },
            )
            return 0

    if _is_yes(os.environ.get("PHASEE_AUTO_UPGRADE_REQUIRE_PIPELINE_OK", "1")):
        pipe = _pipeline_eval(out_dir)
        if not bool(pipe.get("ok", False)):
            _append_state_event(
                state_path,
                {
                    "ts_ms": _now_ms(),
                    "status": "PASS",
                    "note": "blocked_pipeline",
                    "current_profile": current_profile,
                    "next_profile": next_profile,
                    "required_consecutive": int(args.required_consecutive),
                    "consecutive_ok": int(cnt),
                    "oldest_gate_ts_ms": oldest_ts,
                    "newest_gate_ts_ms": newest_ts,
                    "pipeline": pipe,
                    "error_budget": budget,
                    **min_soak_meta,
                },
            )
            _append_alert(
                out_dir,
                {
                    "ts_ms": _now_ms(),
                    "kind": "phase_e_auto_upgrade",
                    "severity": "INFO",
                    "status": "PASS",
                    "note": "blocked_pipeline",
                    "current_profile": current_profile,
                    "next_profile": next_profile,
                    "required_consecutive": int(args.required_consecutive),
                    "consecutive_ok": int(cnt),
                    "oldest_gate_ts_ms": oldest_ts,
                    "newest_gate_ts_ms": newest_ts,
                    "pipeline": pipe,
                    "error_budget": budget,
                    **min_soak_meta,
                },
            )
            return 0

    if _is_yes(os.environ.get("PHASEE_AUTO_UPGRADE_REQUIRE_M14_OK", "1")):
        m14 = _m14_eval(out_dir)
        if not bool(m14.get("ok", False)):
            _append_state_event(
                state_path,
                {
                    "ts_ms": _now_ms(),
                    "status": "PASS",
                    "note": "blocked_m14",
                    "current_profile": current_profile,
                    "next_profile": next_profile,
                    "required_consecutive": int(args.required_consecutive),
                    "consecutive_ok": int(cnt),
                    "oldest_gate_ts_ms": oldest_ts,
                    "newest_gate_ts_ms": newest_ts,
                    "m14": m14,
                    "error_budget": budget,
                    **min_soak_meta,
                },
            )
            _append_alert(
                out_dir,
                {
                    "ts_ms": _now_ms(),
                    "kind": "phase_e_auto_upgrade",
                    "severity": "INFO",
                    "status": "PASS",
                    "note": "blocked_m14",
                    "current_profile": current_profile,
                    "next_profile": next_profile,
                    "required_consecutive": int(args.required_consecutive),
                    "consecutive_ok": int(cnt),
                    "oldest_gate_ts_ms": oldest_ts,
                    "newest_gate_ts_ms": newest_ts,
                    "m14": m14,
                    "error_budget": budget,
                    **min_soak_meta,
                },
            )
            return 0

    min_pnl_days = _get_min_pnl_days(current_profile)
    min_sum_net_income = _get_min_sum_net_income(current_profile)
    if int(min_pnl_days) > 0 or abs(float(min_sum_net_income)) > 1e-12:
        use_soft_gate = _is_yes(os.environ.get("PHASEE_AUTO_UPGRADE_USE_SOFT_PROFIT_GATE", "1"))
        require_no_halt = _is_yes(os.environ.get("PHASEE_AUTO_UPGRADE_REQUIRE_NO_HALT", "0"))
        pnl_ok, pnl = _pnl_days_ok(out_dir, min_days=int(min_pnl_days), min_sum_net_income=float(min_sum_net_income))
        soft_gate = None
        if use_soft_gate and int(min_pnl_days) > 0:
            soft_gate = _run_profitability_soft_gate(out_dir, days=int(min_pnl_days), min_sum_net_income=float(min_sum_net_income), require_no_halt=bool(require_no_halt))
            pnl_ok = (str(soft_gate.get("status", "") or "") == "PASS")
        if not pnl_ok:
            _append_state_event(
                state_path,
                {
                    "ts_ms": _now_ms(),
                    "status": "PASS",
                    "note": "blocked_profitability",
                    "current_profile": current_profile,
                    "next_profile": next_profile,
                    "required_consecutive": int(args.required_consecutive),
                    "consecutive_ok": int(cnt),
                    "oldest_gate_ts_ms": oldest_ts,
                    "newest_gate_ts_ms": newest_ts,
                    "min_pnl_days": int(min_pnl_days),
                    "min_sum_net_income": float(min_sum_net_income),
                    "pnl": pnl,
                    "profitability_soft_gate": soft_gate,
                },
            )
            _append_alert(
                out_dir,
                {
                    "ts_ms": _now_ms(),
                    "kind": "phase_e_auto_upgrade",
                    "severity": "INFO",
                    "status": "PASS",
                    "note": "blocked_profitability",
                    "current_profile": current_profile,
                    "next_profile": next_profile,
                    "required_consecutive": int(args.required_consecutive),
                    "consecutive_ok": int(cnt),
                    "oldest_gate_ts_ms": oldest_ts,
                    "newest_gate_ts_ms": newest_ts,
                    "min_pnl_days": int(min_pnl_days),
                    "min_sum_net_income": float(min_sum_net_income),
                    "pnl": pnl,
                    "profitability_soft_gate": soft_gate,
                },
            )
            return 0

    consistency = _rollout_profile_consistency_eval(root, out_dir, [current_profile, next_profile])
    if not bool(consistency.get("ok", False)):
        _append_alert(
            out_dir,
            {
                "ts_ms": _now_ms(),
                "kind": "phase_e_auto_upgrade",
                "severity": "CRITICAL",
                "status": "FAIL",
                "note": "rollout_profile_inconsistent",
                "current_profile": current_profile,
                "next_profile": next_profile,
                "consistency": consistency,
            },
        )
        return 2

    lines = _read_env(env_path)
    cur_risk = _read_kv(lines, "RISK_POLICY_PATH")
    cur_notional = _read_kv(lines, "MAX_TOTAL_NOTIONAL")
    cur_gate = _read_gate_profile_from_override(gate_override)
    target_notional = _risk_policy_limits_max_total_notional(risk_policy_path)
    if target_notional is None:
        try:
            target_notional = int(LEVEL_TARGETS.get(next_profile, {}).get("max_total_notional", 0) or 0)
        except Exception:
            target_notional = 0
    target_notional = int(target_notional or 0)
    if target_notional <= 0:
        _append_alert(
            out_dir,
            {
                "ts_ms": _now_ms(),
                "kind": "phase_e_auto_upgrade",
                "severity": "CRITICAL",
                "status": "FAIL",
                "note": "missing_target_notional",
                "current_profile": current_profile,
                "next_profile": next_profile,
                "risk_policy_path": risk_policy_path.as_posix(),
            },
        )
        return 2
    if cur_risk.endswith(Path(risk_policy_rel).name) and str(cur_notional).strip() == str(target_notional) and cur_gate.strip() == next_profile:
        _append_state_event(
            state_path,
            {"ts_ms": _now_ms(), "status": "PASS", "note": "already_upgraded", "current_profile": current_profile, "next_profile": next_profile},
        )
        return 0

    if args.dry_run:
        _append_state_event(
            state_path,
            {
                "ts_ms": _now_ms(),
                "status": "PASS",
                "note": "dry_run_would_upgrade",
                "current_profile": current_profile,
                "next_profile": next_profile,
                "required_consecutive": int(args.required_consecutive),
                "consecutive_ok": int(cnt),
                "oldest_gate_ts_ms": oldest_ts,
                "newest_gate_ts_ms": newest_ts,
                "max_age_sec": int(args.max_age_sec),
                **min_soak_meta,
            },
        )
        _append_alert(
            out_dir,
            {
                "ts_ms": _now_ms(),
                "kind": "phase_e_auto_upgrade",
                "severity": "INFO",
                "status": "PASS",
                "note": "dry_run_would_upgrade",
                "current_profile": current_profile,
                "next_profile": next_profile,
                "required_consecutive": int(args.required_consecutive),
                "consecutive_ok": int(cnt),
                "oldest_gate_ts_ms": oldest_ts,
                "newest_gate_ts_ms": newest_ts,
                "max_age_sec": int(args.max_age_sec),
                **min_soak_meta,
            },
        )
        return 0

    if not _is_yes(os.environ.get("PHASEE_ALLOW_AUTO_UPGRADE", "0")):
        payload = {
            "ts_ms": _now_ms(),
            "status": "PASS",
            "note": "upgrade_execution_disabled_set_PHASEE_ALLOW_AUTO_UPGRADE=1",
            "current_profile": current_profile,
            "next_profile": next_profile,
            "required_consecutive": int(args.required_consecutive),
            "consecutive_ok": int(cnt),
            "oldest_gate_ts_ms": oldest_ts,
            "newest_gate_ts_ms": newest_ts,
            "max_age_sec": int(args.max_age_sec),
            **min_soak_meta,
        }
        _append_state_event(state_path, payload)
        _append_alert(out_dir, {"ts_ms": _now_ms(), "kind": "phase_e_auto_upgrade", "severity": "INFO", **payload})
        return 0

    if _control_plane_enforced():
        ok_lock, lock_reason = _acquire_control_plane_lock()
        if not ok_lock:
            payload = {
                "ts_ms": _now_ms(),
                "status": "FAIL",
                "note": "control_plane_lock",
                "lock_reason": lock_reason,
                "current_profile": current_profile,
                "next_profile": next_profile,
                "required_consecutive": int(args.required_consecutive),
                "consecutive_ok": int(cnt),
                "oldest_gate_ts_ms": oldest_ts,
                "newest_gate_ts_ms": newest_ts,
                "max_age_sec": int(args.max_age_sec),
                **min_soak_meta,
            }
            _append_state_event(state_path, payload)
            _append_alert(out_dir, {"ts_ms": _now_ms(), "kind": "phase_e_auto_upgrade", "severity": "WARNING", **payload})
            return 2
        if not _control_plane_unlocked():
            payload = {
                "ts_ms": _now_ms(),
                "status": "FAIL",
                "note": "control_plane_locked",
                "current_profile": current_profile,
                "next_profile": next_profile,
                "required_consecutive": int(args.required_consecutive),
                "consecutive_ok": int(cnt),
                "oldest_gate_ts_ms": oldest_ts,
                "newest_gate_ts_ms": newest_ts,
                "max_age_sec": int(args.max_age_sec),
                **min_soak_meta,
            }
            _append_state_event(state_path, payload)
            _append_alert(out_dir, {"ts_ms": _now_ms(), "kind": "phase_e_auto_upgrade", "severity": "WARNING", **payload})
            return 2

    ts = time.strftime("%Y%m%d_%H%M%S")
    if env_path.exists():
        shutil.copy2(env_path, env_path.with_name(env_path.name + f".bak_{ts}"))
    if gate_override.exists():
        shutil.copy2(gate_override, gate_override.with_name(gate_override.name + f".bak_{ts}"))

    new_lines = _set_env_kv(lines, {"RISK_POLICY_PATH": risk_policy_rel, "MAX_TOTAL_NOTIONAL": str(target_notional)})
    _write_env(env_path, new_lines)
    _write_gate_override(gate_override, next_profile)
    subprocess.run(["systemctl", "daemon-reload"], capture_output=True, text=True)
    subprocess.run(["systemctl", "restart", str(args.executor_service)], capture_output=True, text=True)
    subprocess.run(["systemctl", "restart", str(args.production_gate_timer)], capture_output=True, text=True)

    verify_lines = _read_env(env_path)
    vr = _read_kv(verify_lines, "RISK_POLICY_PATH")
    vn = _read_kv(verify_lines, "MAX_TOTAL_NOTIONAL")
    vg = _read_gate_profile_from_override(gate_override)
    if not vr.endswith(Path(risk_policy_rel).name) or str(vn).strip() != str(target_notional) or vg.strip() != next_profile:
        _append_alert(
            out_dir,
            {
                "ts_ms": _now_ms(),
                "kind": "phase_e_auto_upgrade",
                "severity": "CRITICAL",
                "status": "FAIL",
                "note": "verify_failed",
                "risk_policy_path": vr,
                "max_total_notional": vn,
                "gate_profile": vg,
                "expected_gate_profile": next_profile,
            },
        )
        return 2

    _append_state_event(
        state_path,
        {
            "ts_ms": _now_ms(),
            "status": "PASS",
            "note": "upgraded",
            "current_profile": current_profile,
            "next_profile": next_profile,
            "required_consecutive": int(args.required_consecutive),
            "consecutive_ok": int(cnt),
            "oldest_gate_ts_ms": oldest_ts,
            "newest_gate_ts_ms": newest_ts,
            "max_age_sec": int(args.max_age_sec),
            **min_soak_meta,
        },
    )
    _append_alert(
        out_dir,
        {
            "ts_ms": _now_ms(),
            "kind": "phase_e_auto_upgrade",
            "severity": "INFO",
            "status": "PASS",
            "note": "upgraded",
            "current_profile": current_profile,
            "next_profile": next_profile,
            "required_consecutive": int(args.required_consecutive),
            "consecutive_ok": int(cnt),
            "oldest_gate_ts_ms": oldest_ts,
            "newest_gate_ts_ms": newest_ts,
            "max_age_sec": int(args.max_age_sec),
            **min_soak_meta,
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
