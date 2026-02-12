from __future__ import annotations

import os
from pathlib import Path


def is_yes(v: object) -> bool:
    s = str(v or "").strip().lower()
    return s in {"1", "true", "yes", "y", "on"}


def control_plane_enforced() -> bool:
    return is_yes(os.environ.get("PHASEE_CONTROL_PLANE_ENFORCE", "0"))


def control_plane_unlocked() -> bool:
    if not is_yes(os.environ.get("PHASEE_CONTROL_PLANE_UNLOCK", "0")):
        return False
    token = str(os.environ.get("PHASEE_CONTROL_PLANE_TOKEN", "") or "").strip()
    confirm = str(os.environ.get("PHASEE_CONTROL_PLANE_TOKEN_CONFIRM", "") or "").strip()
    return bool(token) and token == confirm


def acquire_control_plane_lock() -> tuple[bool, str]:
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

