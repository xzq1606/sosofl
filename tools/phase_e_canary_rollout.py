from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_env_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [ln.rstrip("\n") for ln in _read_text(path).splitlines()]


def _write_env_lines(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(("\n".join(lines).rstrip() + "\n"), encoding="utf-8")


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


def _read_kv(lines: list[str], key: str) -> str:
    k = str(key).strip() + "="
    for ln in lines:
        s = str(ln or "").strip()
        if s.startswith(k):
            return s.split("=", 1)[1].strip()
    return ""


def _read_json(path: Path) -> dict | None:
    if not path.exists() or not path.is_file():
        return None
    try:
        obj = json.loads(_read_text(path))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _is_yes(v: object) -> bool:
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


def _read_gate_profile_from_override(path: Path) -> str:
    if not path.exists():
        return ""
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


def _decision_bundle_allows_change(bundle: dict) -> tuple[bool, str]:
    if not isinstance(bundle, dict) or not bundle:
        return False, "missing_decision_bundle"
    if bool(bundle.get("freeze_change", False)):
        return False, "freeze_change=true"
    decision = str(bundle.get("decision", "") or "").strip().upper()
    action = str(bundle.get("action", "") or "").strip().upper()
    if decision != "GO":
        return False, f"decision={decision or 'UNKNOWN'}"
    if action and action != "CONTINUE":
        return False, f"action={action}"
    suggested = bundle.get("suggested_actions", [])
    suggested = suggested if isinstance(suggested, list) else []
    deny = {"DO_NOT_UPGRADE", "HOLD_UPGRADE", "FREEZE_CHANGES"}
    for a in suggested:
        if not isinstance(a, dict):
            continue
        nm = str(a.get("action", "") or "").strip().upper()
        if nm in deny:
            reason = str(a.get("reason", "") or "").strip()
            if reason:
                return False, f"suggested_action={nm}:{reason}"
            return False, f"suggested_action={nm}"
    return True, "PASS"


def _load_profile_env(profile_name: str) -> tuple[dict[str, str], str | None]:
    name = str(profile_name or "").strip()
    if not name:
        return {}, None
    from tools.runtime_env import load_profile

    prof = load_profile(name)
    if not isinstance(prof, dict):
        return {}, None
    env = prof.get("env", {}) if isinstance(prof.get("env", {}), dict) else {}
    env_out: dict[str, str] = {}
    for k, v in env.items():
        if v is None:
            continue
        kk = str(k).strip()
        if not kk:
            continue
        env_out[kk] = str(v)
    path = (_repo_root() / "configs" / "profiles" / f"{name}.json").as_posix()
    return env_out, path


def _risk_policy_max_total_notional(policy_path: Path) -> int | None:
    obj = _read_json(policy_path) or {}
    limits = obj.get("limits", {}) if isinstance(obj.get("limits", {}), dict) else {}
    try:
        v = int(limits.get("max_total_notional", 0) or 0)
        return v if v > 0 else None
    except Exception:
        return None


def _run_dir(out_root: Path) -> Path:
    ts = time.strftime("%Y%m%d_%H%M%S")
    p = out_root / "canary_rollouts" / f"run_{ts}"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _write_env_change_marker(out_root: Path, *, run_dir: Path, kind: str, desired: dict[str, str] | None = None) -> Path | None:
    try:
        p = out_root / "phase_e_env_change_marker.json"
        obj = {
            "schema": "phase_e_env_change_marker_v1",
            "ts_ms": _now_ms(),
            "output_dir": out_root.as_posix(),
            "run_dir": run_dir.as_posix(),
            "kind": str(kind),
            "desired": (desired or {}),
        }
        p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return p
    except Exception:
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="phase_e_canary_rollout")
    ap.add_argument("--output-dir", default="", help="覆盖 OUTPUT_DIR（默认读取环境变量）")
    ap.add_argument("--mode", choices=["profile", "risk_policy", "notional", "notional_scaler"], required=True)
    ap.add_argument("--profile", default="")
    ap.add_argument("--risk-policy-path", default="")
    ap.add_argument("--max-total-notional", default="")
    ap.add_argument("--scaler-report-path", default="", help="notional_scaler_report.json 路径（默认 OUTPUT_DIR/notional_scaler_report.json）")
    ap.add_argument("--rollback-run-dir", default="", help="回滚到某次 run_*/before_* 快照")
    ap.add_argument("--env-path", default="/etc/quant-sosofl/env.phase_e")
    ap.add_argument("--gate-override-path", default="/etc/systemd/system/quant-sosofl-phasee-production-gate.service.d/override.conf")
    ap.add_argument("--executor-service", default="quant-sosofl-phasee-executor-loop.service")
    ap.add_argument("--production-gate-timer", default="quant-sosofl-phasee-production-gate.timer")
    ap.add_argument("--require-decision-bundle-go", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    out_root = Path(out)
    run_dir = _run_dir(out_root)

    env_path = Path(str(args.env_path))
    gate_override = Path(str(args.gate_override_path))

    if str(args.rollback_run_dir or "").strip():
        run_dir = Path(str(args.rollback_run_dir)).resolve()
        before_env_p = run_dir / "before_env.phase_e"
        before_gate_p = run_dir / "before_gate_override.conf"
        if not before_env_p.exists():
            report = {"ok": False, "ts_ms": _now_ms(), "mode": "rollback", "error": "missing_before_env", "run_dir": run_dir.as_posix()}
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 2

        before_env = _read_env_lines(before_env_p)
        before_gate_text = _read_text(before_gate_p) if before_gate_p.exists() else ""
        report = {
            "ok": True,
            "ts_ms": _now_ms(),
            "output_dir": out_root.as_posix(),
            "run_dir": run_dir.as_posix(),
            "mode": "rollback",
            "dry_run": bool(args.dry_run),
            "apply": bool(args.apply),
            "env_path": env_path.as_posix(),
            "gate_override_path": gate_override.as_posix(),
            "would_change": True,
            "applied": False,
        }
        (run_dir / "canary_rollout_rollback_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if bool(args.dry_run) or not bool(args.apply):
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0

        if _control_plane_enforced():
            ok_lock, lock_reason = _acquire_control_plane_lock()
            if not ok_lock:
                report = {**report, "ok": False, "error": "control_plane_lock", "lock_reason": lock_reason}
                (run_dir / "canary_rollout_rollback_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 2
            if not _control_plane_unlocked():
                report = {**report, "ok": False, "error": "control_plane_locked"}
                (run_dir / "canary_rollout_rollback_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print(json.dumps(report, ensure_ascii=False, indent=2))
                return 2

        ts = time.strftime("%Y%m%d_%H%M%S")
        if env_path.exists():
            shutil.copy2(env_path, env_path.with_name(env_path.name + f".bak_{ts}"))
        if gate_override.exists():
            shutil.copy2(gate_override, gate_override.with_name(gate_override.name + f".bak_{ts}"))

        _write_env_lines(env_path, before_env)
        if before_gate_text:
            gate_override.parent.mkdir(parents=True, exist_ok=True)
            gate_override.write_text(before_gate_text, encoding="utf-8")

        def _sys(cmd: list[str]) -> dict:
            try:
                p = subprocess.run(cmd, capture_output=True, text=True)
                return {"argv": cmd, "returncode": int(p.returncode), "stdout": (p.stdout or "")[-4000:], "stderr": (p.stderr or "")[-4000:]}
            except Exception as e:
                return {"argv": cmd, "returncode": 127, "stderr": str(e)}

        sysd = {}
        sysd["daemon_reload"] = _sys(["systemctl", "daemon-reload"])
        sysd["restart_executor"] = _sys(["systemctl", "restart", str(args.executor_service)])
        sysd["restart_gate_timer"] = _sys(["systemctl", "restart", str(args.production_gate_timer)])
        report = {**report, "applied": True, "systemd": sysd}
        _ = _write_env_change_marker(out_root, run_dir=run_dir, kind="rollback", desired={})
        (run_dir / "canary_rollout_rollback_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if bool(report.get("ok", False)) else 2

    bundle = _read_json(out_root / "decision_bundle.json") or {}
    decision_gate = {"enforced": bool(args.require_decision_bundle_go), "ok": None, "detail": None}
    if bool(args.require_decision_bundle_go):
        ok_db, msg_db = _decision_bundle_allows_change(bundle)
        decision_gate = {"enforced": True, "ok": bool(ok_db), "detail": msg_db}
        if not ok_db:
            report = {
                "ok": False,
                "ts_ms": _now_ms(),
                "mode": str(args.mode),
                "dry_run": bool(args.dry_run),
                "apply": bool(args.apply),
                "error": "decision_bundle_block",
                "decision_bundle_gate": decision_gate,
            }
            (run_dir / "canary_rollout_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 2

    before_env = _read_env_lines(env_path)
    before_gate_profile = _read_gate_profile_from_override(gate_override) or str(os.environ.get("PHASEE_PRODUCTION_GATE_PROFILE", "") or "").strip()
    before = {
        "env_path": env_path.as_posix(),
        "gate_override_path": gate_override.as_posix(),
        "ACCEPTANCE_PROFILE": _read_kv(before_env, "ACCEPTANCE_PROFILE"),
        "RISK_POLICY_PATH": _read_kv(before_env, "RISK_POLICY_PATH"),
        "MAX_TOTAL_NOTIONAL": _read_kv(before_env, "MAX_TOTAL_NOTIONAL"),
        "PHASEE_PRODUCTION_GATE_PROFILE": before_gate_profile,
    }

    desired: dict[str, str] = {}
    desired_gate_profile = before_gate_profile

    if str(args.mode) == "profile":
        prof_name = str(args.profile or "").strip()
        overlay, _ = _load_profile_env(prof_name)
        if not overlay:
            report = {"ok": False, "ts_ms": _now_ms(), "mode": "profile", "error": "missing_profile_env", "profile": prof_name}
            (run_dir / "canary_rollout_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 2
        if "RISK_POLICY_PATH" in overlay:
            desired["RISK_POLICY_PATH"] = overlay["RISK_POLICY_PATH"]
        if "MAX_TOTAL_NOTIONAL" in overlay:
            desired["MAX_TOTAL_NOTIONAL"] = overlay["MAX_TOTAL_NOTIONAL"]
        desired["ACCEPTANCE_PROFILE"] = prof_name
        desired_gate_profile = prof_name
    elif str(args.mode) == "risk_policy":
        rp = str(args.risk_policy_path or "").strip()
        if not rp:
            report = {"ok": False, "ts_ms": _now_ms(), "mode": "risk_policy", "error": "missing_risk_policy_path"}
            (run_dir / "canary_rollout_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 2
        desired["RISK_POLICY_PATH"] = rp
        mtn = None
        try:
            p = Path(rp)
            if not p.is_absolute():
                p = _repo_root() / p
            mtn = _risk_policy_max_total_notional(p)
        except Exception:
            mtn = None
        if mtn is not None:
            desired["MAX_TOTAL_NOTIONAL"] = str(int(mtn))
    elif str(args.mode) == "notional_scaler":
        rp = str(args.scaler_report_path or "").strip()
        p = Path(rp) if rp else (out_root / "notional_scaler_report.json")
        if not p.is_absolute():
            p = out_root / p
        rep = _read_json(p) or {}
        rec = rep.get("recommended_max_total_notional", None)
        v = None
        try:
            if rec is not None:
                v = int(float(rec))
        except Exception:
            v = None
        if v is None or v <= 0:
            report = {"ok": False, "ts_ms": _now_ms(), "mode": "notional_scaler", "error": "missing_recommended_max_total_notional", "scaler_report_path": p.as_posix()}
            (run_dir / "canary_rollout_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 2
        desired["MAX_TOTAL_NOTIONAL"] = str(int(v))
    else:
        v = str(args.max_total_notional or "").strip()
        if not v:
            report = {"ok": False, "ts_ms": _now_ms(), "mode": "notional", "error": "missing_max_total_notional"}
            (run_dir / "canary_rollout_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 2
        desired["MAX_TOTAL_NOTIONAL"] = v

    after_env = _set_env_kv(before_env, desired)
    changed_keys = [k for k in ["ACCEPTANCE_PROFILE", "RISK_POLICY_PATH", "MAX_TOTAL_NOTIONAL"] if before.get(k, "") != desired.get(k, before.get(k, ""))]
    gate_changed = str(desired_gate_profile).strip() != str(before_gate_profile).strip()
    would_change = bool(changed_keys or gate_changed)

    report = {
        "ok": True,
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "run_dir": run_dir.as_posix(),
        "mode": str(args.mode),
        "dry_run": bool(args.dry_run),
        "apply": bool(args.apply),
        "decision_bundle_gate": decision_gate,
        "before": before,
        "desired": {**desired, "PHASEE_PRODUCTION_GATE_PROFILE": desired_gate_profile},
        "changed_keys": changed_keys,
        "gate_profile_changed": bool(gate_changed),
        "would_change": bool(would_change),
        "applied": False,
        "systemd": {},
    }

    (run_dir / "before_env.phase_e").write_text("\n".join(before_env).rstrip() + "\n", encoding="utf-8")
    if gate_override.exists():
        (run_dir / "before_gate_override.conf").write_text(_read_text(gate_override), encoding="utf-8")
    (run_dir / "canary_rollout_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if bool(args.dry_run) or not bool(args.apply) or not would_change:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    if _control_plane_enforced():
        ok_lock, lock_reason = _acquire_control_plane_lock()
        if not ok_lock:
            report = {**report, "ok": False, "error": "control_plane_lock", "lock_reason": lock_reason}
            (run_dir / "canary_rollout_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 2
        if not _control_plane_unlocked():
            report = {**report, "ok": False, "error": "control_plane_locked"}
            (run_dir / "canary_rollout_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 2

    ts = time.strftime("%Y%m%d_%H%M%S")
    if env_path.exists():
        shutil.copy2(env_path, env_path.with_name(env_path.name + f".bak_{ts}"))
    if gate_override.exists():
        shutil.copy2(gate_override, gate_override.with_name(gate_override.name + f".bak_{ts}"))

    _write_env_lines(env_path, after_env)
    if gate_changed:
        _write_gate_override(gate_override, desired_gate_profile)

    def _sys(cmd: list[str]) -> dict:
        try:
            p = subprocess.run(cmd, capture_output=True, text=True)
            return {"argv": cmd, "returncode": int(p.returncode), "stdout": (p.stdout or "")[-4000:], "stderr": (p.stderr or "")[-4000:]}
        except Exception as e:
            return {"argv": cmd, "returncode": 127, "stderr": str(e)}

    sysd = {}
    sysd["daemon_reload"] = _sys(["systemctl", "daemon-reload"])
    sysd["restart_executor"] = _sys(["systemctl", "restart", str(args.executor_service)])
    sysd["restart_gate_timer"] = _sys(["systemctl", "restart", str(args.production_gate_timer)])

    verify = _read_env_lines(env_path)
    bad = []
    for k in desired.keys():
        if _read_kv(verify, k) != desired[k]:
            bad.append(k)
    vg = _read_gate_profile_from_override(gate_override) if gate_changed else before_gate_profile
    if gate_changed and str(vg).strip() != str(desired_gate_profile).strip():
        bad.append("PHASEE_PRODUCTION_GATE_PROFILE")

    report = {**report, "applied": True, "systemd": sysd, "verify_failed_keys": bad, "after": {"RISK_POLICY_PATH": _read_kv(verify, "RISK_POLICY_PATH"), "MAX_TOTAL_NOTIONAL": _read_kv(verify, "MAX_TOTAL_NOTIONAL"), "ACCEPTANCE_PROFILE": _read_kv(verify, "ACCEPTANCE_PROFILE"), "PHASEE_PRODUCTION_GATE_PROFILE": vg}}
    if bad:
        report = {**report, "ok": False, "error": "verify_failed"}
    if bool(report.get("ok", False)):
        _ = _write_env_change_marker(out_root, run_dir=run_dir, kind="apply", desired={k: str(v) for k, v in desired.items()})

    (run_dir / "after_env.phase_e").write_text("\n".join(verify).rstrip() + "\n", encoding="utf-8")
    if gate_override.exists():
        (run_dir / "after_gate_override.conf").write_text(_read_text(gate_override), encoding="utf-8")
    (run_dir / "canary_rollout_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if bool(report.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())
