import os
import subprocess
import sys
import time
import json
from pathlib import Path


def _acquire_single_instance() -> bool:
    if os.name != "nt":
        try:
            from tools.runtime_env import get_lock_dir
            from tools.single_instance import lock_payload_json, try_acquire_flock

            p = Path(get_lock_dir()) / "fast_gate.lock"
            ok, _ = try_acquire_flock(p, lock_payload_json())
            return ok
        except Exception:
            return False
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, "Global\\QuantSoSoFl-FastGate")
        if not handle:
            return False
        if ctypes.get_last_error() == 183:
            return False
        globals()["_fast_gate_mutex_handle"] = handle
        return True
    except Exception:
        return False


def _current_run_id() -> str | None:
    try:
        from tools.acceptance_run_registry import get_current_run_id

        return get_current_run_id()
    except Exception:
        return None


def _append_alert(kind: str, note: str | None = None, **extra):
    try:
        from tools.runtime_env import get_output_dir

        output_dir = get_output_dir()
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        payload = {"ts_ms": int(time.time() * 1000), "run_id": _current_run_id(), "kind": kind, "note": note}
        payload.update(extra)
        with (Path(output_dir) / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _load_profile(name: str) -> dict:
    try:
        from tools.runtime_env import load_profile

        return load_profile(name)
    except Exception:
        return {}


def _executor_loop_mutex_exists() -> bool:
    if os.name != "nt":
        try:
            from pathlib import Path
            from tools.runtime_env import get_lock_dir
            from tools.single_instance import try_check_flock_held

            lock_dir = get_lock_dir()
            p = Path(lock_dir) / "executor_loop.lock"
            held, _ = try_check_flock_held(p)
            return bool(held)
        except Exception:
            return False
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.OpenMutexW.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        handle = kernel32.OpenMutexW(0x00100000, False, "Global\\QuantSoSoFl-ExecutorLoop")
        if not handle:
            kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
            kernel32.CreateMutexW.restype = wintypes.HANDLE
            h2 = kernel32.CreateMutexW(None, False, "Global\\QuantSoSoFl-ExecutorLoop")
            if not h2:
                return False
            exists = ctypes.get_last_error() == 183
            kernel32.CloseHandle(h2)
            return exists
        kernel32.CloseHandle(handle)
        return True
    except Exception:
        return False


def _load_m6_cfg(path: str) -> dict:
    try:
        import json
        from pathlib import Path

        p = Path(path)
        if not p.exists():
            return {}
        obj = json.loads(p.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}

def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _guard_drill_env() -> None:
    if _is_yes(os.environ.get("DRILL_MODE")):
        return
    force_fail = _is_yes(os.environ.get("BINANCE_CONNECTIVITY_FORCE_FAIL"))
    skew_raw = str(os.environ.get("BINANCE_CONNECTIVITY_FORCE_SERVER_TIME_SKEW_MS", "") or "").strip()
    skew_nonzero = bool(skew_raw) and skew_raw not in {"0", "0.0"}
    if force_fail or skew_nonzero:
        _append_alert(
            "drill_env_detected",
            "NO-GO",
            force_fail=bool(force_fail),
            time_skew_ms=skew_raw if skew_raw else "0",
        )
        raise SystemExit("FAST_GATE NO-GO: drill env detected (set DRILL_MODE=1 to allow)")


def main():
    if not _acquire_single_instance():
        _append_alert("fast_gate_single_instance_denied", "SKIP")
        return
    _guard_drill_env()
    exe = sys.executable
    argv = sys.argv[1:]
    profile = None
    if "--profile" in argv:
        i = argv.index("--profile")
        if i + 1 < len(argv):
            profile = argv[i + 1]
    if profile is None:
        profile = os.environ.get("ACCEPTANCE_PROFILE", "").strip() or None
    cfg = "configs/m6_acceptance_smoke.json"
    loops = 20
    loop_seconds = 15
    if profile:
        prof = _load_profile(profile)
        cfg = str(prof.get("m6_cfg") or cfg)
        if bool(prof.get("fast_gate_quick", False)):
            argv = list(argv) + ["--quick"]
    if "--quick" in argv:
        cfg = "configs/m6_acceptance_dev_quick.json"
        loops = 6
        loop_seconds = 10
    from tools.runtime_env import apply_env_overlay, get_profile_env

    env = apply_env_overlay(dict(os.environ), get_profile_env(profile), override_existing=False)
    os.environ.update(env)
    try:
        from tools.acceptance_run_registry import start_run

        start_run(profile=str(profile or ""), note="fast_gate")
    except Exception:
        pass
    _append_alert("fast_gate_start", None, quick=("--quick" in argv), cfg=cfg)
    env["LOOP_SECONDS"] = str(loop_seconds)
    env["MAX_LOOPS"] = str(loops)
    if _executor_loop_mutex_exists():
        if "--no-wait" not in argv:
            m6 = _load_m6_cfg(cfg)
            min_hours_covered = float(m6.get("min_hours_covered", 0) or 0)
            max_gap_sec = float(m6.get("max_snapshot_gap_sec", 180) or 180)
            wait_sec = max(int(min_hours_covered * 3600) + int(max_gap_sec) + 5, int(max_gap_sec * 2) + 2)
            end = time.time() + max(1, int(wait_sec))
            while True:
                now = time.time()
                if now >= end:
                    break
                remain = int(end - now)
                step = min(10, max(1, remain))
                _append_alert("fast_gate_heartbeat", "waiting_snapshots", remain_sec=remain, cfg=cfg)
                print(f"FAST_GATE waiting for snapshots... remain_sec={remain} cfg={cfg}", flush=True)
                time.sleep(step)
    else:
        subprocess.run([exe, "run_executor_loop.py"], env=env)
    env["GATE_IGNORE_OPS_PAUSE"] = "1"
    p = subprocess.run(
        [exe, "-m", "tools.production_gate", "--m6-cfg", cfg],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    out = (p.stdout or "").strip()
    print(out)
    if p.returncode != 0:
        _append_alert("fast_gate_end", "FAIL", cfg=cfg, exit_code=int(p.returncode))
        raise SystemExit("FAST_GATE NO-GO: production_gate(s) failed")
    _append_alert("fast_gate_end", "PASS", cfg=cfg, exit_code=0)
    print("FAST_GATE GO")


if __name__ == "__main__":
    main()
