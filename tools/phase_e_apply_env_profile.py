from __future__ import annotations

import argparse
import json
import os
import shutil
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


def _set_env_kv(lines: list[str], kv: dict[str, str], *, override_existing: bool) -> list[str]:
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
            if override_existing:
                out.append(f"{k}={kv[k]}")
                seen.add(k)
            else:
                cur = ln.split("=", 1)[1].strip()
                if cur:
                    out.append(ln)
                    seen.add(k)
                else:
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


def _read_json(path: Path) -> dict | None:
    if not path.exists() or not path.is_file():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _read_decision_bundle(output_dir: str, decision_bundle_path: str = "") -> dict:
    p = Path(str(decision_bundle_path or "").strip())
    if not str(p):
        p = Path(output_dir) / "decision_bundle.json"
    elif not p.is_absolute():
        p = Path(output_dir) / p
    obj = _read_json(p) or {}
    return obj if isinstance(obj, dict) else {}


def _decision_bundle_allows_apply(decision_bundle: dict) -> tuple[bool, str]:
    if not isinstance(decision_bundle, dict) or not decision_bundle:
        return False, "missing_decision_bundle"
    decision = str(decision_bundle.get("decision", "") or "").strip().upper()
    action = str(decision_bundle.get("action", "") or "").strip().upper()
    freeze_change = bool(decision_bundle.get("freeze_change", False))
    suggested = decision_bundle.get("suggested_actions", [])
    suggested = suggested if isinstance(suggested, list) else []
    deny = {
        "HOLD_UPGRADE",
        "DO_NOT_UPGRADE",
        "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO",
        "BLOCK",
        "HOLD",
        "PAUSE_ENTRIES",
        "ONLY_REDUCE",
        "FLATTEN",
    }
    for a in suggested:
        if not isinstance(a, dict):
            continue
        nm = str(a.get("action", "") or "").strip().upper()
        if nm in deny:
            return False, f"suggested_action={nm}"
    if freeze_change:
        return False, "freeze_change=true"
    if decision != "GO":
        return False, f"decision={decision or 'UNKNOWN'}"
    if action and action != "CONTINUE":
        return False, f"action={action}"
    return True, "PASS"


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


def _load_profile_env(profile_name: str) -> tuple[dict[str, str], str | None]:
    name = str(profile_name or "").strip()
    if not name:
        return {}, None
    try:
        from tools.runtime_env import load_profile
    except Exception:
        from runtime_env import load_profile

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
    root = _repo_root()
    path = (root / "configs" / "profiles" / f"{name}.json").as_posix()
    return env_out, path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True)
    ap.add_argument("--env-path", default="/etc/quant-sosofl/env.phase_e")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--require-decision-bundle-go", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--decision-bundle-path", default="")
    ap.add_argument("--no-override-existing", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    profile = str(args.profile or "").strip()
    env_path = Path(str(args.env_path))
    override_existing = not bool(args.no_override_existing)
    out_dir = str(args.output_dir or "").strip()
    if not out_dir:
        if _is_yes(os.environ.get("PHASEE_REQUIRE_DECISION_BUNDLE_GO", "0")) or str(args.decision_bundle_path or "").strip():
            out_dir = str(os.environ.get("OUTPUT_DIR", "") or "").strip()

    overlay, prof_path = _load_profile_env(profile)
    if not overlay:
        print(
            json.dumps(
                {
                    "ok": False,
                    "ts_ms": _now_ms(),
                    "error": "missing_profile_env",
                    "profile": profile,
                    "profile_path": prof_path,
                },
                ensure_ascii=False,
            )
        )
        return 2

    before = _read_env_lines(env_path)
    after = _set_env_kv(before, overlay, override_existing=override_existing)

    changed_keys = []
    for k in sorted(overlay.keys()):
        if _read_kv(before, k) != _read_kv(after, k):
            changed_keys.append(k)

    result = {
        "ok": True,
        "ts_ms": _now_ms(),
        "profile": profile,
        "profile_path": prof_path,
        "env_path": env_path.as_posix(),
        "override_existing": bool(override_existing),
        "dry_run": bool(args.dry_run),
        "changed": bool(changed_keys),
        "changed_keys": changed_keys,
    }

    if args.dry_run or not changed_keys:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if bool(args.require_decision_bundle_go):
        if not out_dir:
            result = {**result, "decision_bundle_gate": {"enforced": False, "reason": "missing_output_dir"}}
        else:
            db = _read_decision_bundle(out_dir, str(args.decision_bundle_path or "").strip())
            ok_db, msg_db = _decision_bundle_allows_apply(db)
            result = {**result, "decision_bundle_gate": {"enforced": True, "ok": bool(ok_db), "detail": msg_db}}
            if not ok_db:
                result = {**result, "ok": False, "error": "decision_bundle_block"}
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 2

    if _control_plane_enforced():
        ok_lock, lock_reason = _acquire_control_plane_lock()
        if not ok_lock:
            result = {**result, "ok": False, "error": "control_plane_lock", "lock_reason": lock_reason}
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 2
        if not _control_plane_unlocked():
            result = {**result, "ok": False, "error": "control_plane_locked"}
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 2

    ts = time.strftime("%Y%m%d_%H%M%S")
    if env_path.exists():
        shutil.copy2(env_path, env_path.with_name(env_path.name + f".bak_{ts}"))

    _write_env_lines(env_path, after)
    verify = _read_env_lines(env_path)
    bad = []
    for k in changed_keys:
        if _read_kv(verify, k) != _read_kv(after, k):
            bad.append(k)
    if bad:
        print(
            json.dumps(
                {
                    "ok": False,
                    "ts_ms": _now_ms(),
                    "error": "verify_failed",
                    "bad_keys": bad,
                    **result,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
