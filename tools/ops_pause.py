import argparse
import json
import os
import time
from pathlib import Path


def _state_path() -> Path:
    output_dir = os.environ.get("OUTPUT_DIR", "reports")
    return Path(output_dir) / "ops_state.json"


def _read_state(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _write_state(path: Path, state: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["on", "off", "status"])
    ap.add_argument("--reason", default="")
    args = ap.parse_args()

    path = _state_path()
    state = _read_state(path)
    now_ms = int(time.time() * 1000)

    if args.action == "status":
        pause_entries = bool(state.get("pause_entries", False))
        print(f"pause_entries={pause_entries} ({path.as_posix()})")
        return

    try:
        from tools.phase_e_control_plane import acquire_control_plane_lock, control_plane_enforced, control_plane_unlocked
    except Exception:
        acquire_control_plane_lock = None
        control_plane_enforced = lambda: False
        control_plane_unlocked = lambda: True

    if bool(control_plane_enforced()):
        if not bool(control_plane_unlocked()):
            raise SystemExit("PHASEE_CONTROL_PLANE locked (set PHASEE_CONTROL_PLANE_UNLOCK=1 and matching TOKEN/TOKEN_CONFIRM)")
        if callable(acquire_control_plane_lock):
            ok, reason = acquire_control_plane_lock()
            if not ok:
                raise SystemExit(f"PHASEE_CONTROL_PLANE busy: {reason}")

    pause_entries = args.action == "on"
    state["pause_entries"] = pause_entries
    state["ts_ms"] = now_ms
    reason = str(args.reason or "").strip() or str(os.environ.get("OPS_PAUSE_REASON", "") or "").strip()
    if pause_entries:
        if reason:
            state["reason"] = reason
        else:
            state.pop("reason", None)
    else:
        prev = str(state.get("reason", "") or "").strip()
        if prev:
            state["last_reason"] = prev
        state.pop("reason", None)
        if reason:
            state["last_reason"] = reason
    _write_state(path, state)
    print(f"SET pause_entries={pause_entries} -> {path.as_posix()}")


if __name__ == "__main__":
    main()
