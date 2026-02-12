import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _acquire_single_instance() -> bool:
    if os.name != "nt":
        return _acquire_file_lock()
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, "Global\\QuantSoSoFl-Supervisor")
        if not handle:
            return False
        if ctypes.get_last_error() == 183:
            return False
        globals()["_supervisor_mutex_handle"] = handle
        return True
    except Exception:
        return False


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if os.name == "nt":
            p = subprocess.run(
                ["powershell", "-NoProfile", "-Command", f"Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue | Out-Null"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return int(p.returncode) == 0
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _acquire_file_lock() -> bool:
    try:
        from tools.runtime_env import get_lock_dir
        from tools.single_instance import lock_payload_json, try_acquire_flock

        lock_dir = get_lock_dir()
        p = Path(lock_dir) / "supervisor.lock"
        ok, reason = try_acquire_flock(p, lock_payload_json())
        return ok
    except Exception:
        return False


def _executor_loop_running() -> bool:
    try:
        if os.name != "nt":
            from tools.runtime_env import get_lock_dir
            from tools.single_instance import try_check_flock_held

            lock_dir = get_lock_dir()
            held, _ = try_check_flock_held(Path(lock_dir) / "executor_loop.lock")
            return bool(held)
        try:
            from tools.runtime_env import get_output_dir

            output_dir = get_output_dir()
        except Exception:
            output_dir = os.environ.get("OUTPUT_DIR", "reports").strip() or "reports"
        p = Path(output_dir) / "executor_loop.lock"
        if not p.exists():
            return False
        try:
            st = json.loads(p.read_text(encoding="utf-8").strip() or "{}")
        except Exception:
            st = None
        pid = 0
        if isinstance(st, dict):
            try:
                pid = int(st.get("pid", 0) or 0)
            except Exception:
                pid = 0
        return pid > 0 and _pid_alive(pid)
    except Exception:
        return False


def _append_alert(kind: str, note: str | None = None, **extra):
    try:
        try:
            from tools.runtime_env import get_output_dir

            output_dir = get_output_dir()
        except Exception:
            output_dir = os.environ.get("OUTPUT_DIR", "reports").strip() or "reports"
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        run_id = None
        try:
            from tools.acceptance_run_registry import get_current_run_id

            run_id = get_current_run_id()
        except Exception:
            run_id = None
        payload = {"ts_ms": int(time.time() * 1000), "run_id": run_id, "kind": kind, "note": note}
        payload.update(extra)
        with (Path(output_dir) / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _run_notifier(py: Path):
    try:
        _run_py(py, ["-m", "tools.telegram_notifier", "--once"], timeout_sec=20)
    except Exception:
        pass


def _ops_pause_status(py: Path) -> bool | None:
    try:
        p = subprocess.run(
            [str(py), "-m", "tools.ops_pause", "status"],
            cwd=str(Path.cwd()),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=30,
        )
        out = (p.stdout or "").strip()
        if "pause_entries=True" in out:
            return True
        if "pause_entries=False" in out:
            return False
        return None
    except Exception:
        return None


def _run_ps(ps1_path: Path, args: list[str] | None = None, timeout_sec: int | None = None) -> int:
    ps = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    argv = [str(ps), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1_path)]
    if args:
        argv += args
    try:
        p = subprocess.run(argv, cwd=str(Path.cwd()), timeout=timeout_sec)
        return int(p.returncode)
    except subprocess.TimeoutExpired:
        return 124
    except Exception:
        return 1


def _run_py(py: Path, argv: list[str], env: dict | None = None, timeout_sec: int | None = None) -> int:
    try:
        p = subprocess.run([str(py)] + argv, cwd=str(Path.cwd()), env=env, timeout=timeout_sec)
        return int(p.returncode)
    except subprocess.TimeoutExpired:
        return 124
    except Exception:
        return 1


def _run_fast_gate(root: Path, py: Path, quick: bool) -> int:
    prof = str(os.environ.get("ACCEPTANCE_PROFILE", "") or "").strip()
    if os.name == "nt":
        ps_args = []
        if quick:
            ps_args += ["-Quick"]
        if prof:
            ps_args += ["-Profile", prof]
        return _run_ps(root / "scripts" / "run_fast_gate.ps1", ps_args if ps_args else None, timeout_sec=45 * 60)
    argv = ["-m", "tools.fast_gate"]
    if quick:
        argv.append("--quick")
    if prof:
        argv += ["--profile", prof]
    return _run_py(py, argv, timeout_sec=45 * 60)


def _start_executor_loop(py: Path) -> None:
    if _executor_loop_running():
        return
    loop = Path.cwd() / "run_executor_loop.py"
    try:
        subprocess.Popen(
            [str(py), str(loop)],
            cwd=str(Path.cwd()),
            creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def _sleep_with_heartbeat(seconds: int, phase: str, beat_sec: int = 60):
    end = time.time() + max(0, seconds)
    while True:
        now = time.time()
        if now >= end:
            return
        remain = int(end - now)
        step = min(max(1, beat_sec), max(1, remain))
        _append_alert("supervisor_heartbeat", phase, remain_sec=remain)
        time.sleep(step)


def main():
    if os.name == "nt":
        allow = str(os.environ.get("ALLOW_LOCAL_SOAK", "") or "").strip().upper() in {"1", "TRUE", "YES", "Y"}
        if not allow:
            raise SystemExit("Refusing to run supervisor on Windows. Run on server or set ALLOW_LOCAL_SOAK=1.")

    parser = argparse.ArgumentParser()
    parser.add_argument("--fast-gate-minutes", type=int, default=10)
    parser.add_argument("--watch-interval-sec", type=int, default=60)
    parser.add_argument("--backoff-sec-on-fail", type=int, default=300)
    parser.add_argument("--soak-mode", choices=["2h", "3h", "24h"], default="2h")
    parser.add_argument("--soak-cfg", default="")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    root = Path.cwd()
    prof_name = os.environ.get("ACCEPTANCE_PROFILE", "").strip()
    if prof_name:
        try:
            from tools.runtime_env import apply_env_overlay, get_profile_env

            os.environ.update(apply_env_overlay(dict(os.environ), get_profile_env(prof_name), override_existing=False))
        except Exception:
            pass
    if os.name == "nt":
        py = root / ".venv" / "Scripts" / "python.exe"
    else:
        py = root / ".venv" / "bin" / "python"
    if not py.exists():
        _append_alert("missing_venv_python", str(py))
        raise SystemExit(13)

    enable_continuity = str(os.environ.get("PHASEE_CONTINUITY_CHECK", "1") or "1").strip().upper() not in {
        "0",
        "OFF",
        "FALSE",
        "NO",
        "DISABLE",
        "DISABLED",
    }

    if not _acquire_single_instance():
        _append_alert("supervisor_single_instance_denied", "SKIP")
        return
    try:
        from tools.acceptance_run_registry import start_run

        start_run(profile=os.environ.get("ACCEPTANCE_PROFILE", "").strip())
    except Exception:
        pass

    if args.soak_mode == "2h" and not args.soak_cfg:
        args.soak_cfg = "configs/m6_acceptance_2h.json"
    if args.soak_mode == "3h" and not args.soak_cfg:
        args.soak_cfg = "configs/m6_acceptance.json"
    if args.soak_mode == "24h" and not args.soak_cfg:
        args.soak_cfg = "configs/m6_acceptance_24h.json"

    next_fast_gate = 0.0
    backoff = max(30, int(args.backoff_sec_on_fail))
    phase = "init"
    _append_alert("supervisor_start", phase, soak_mode=args.soak_mode, soak_cfg=args.soak_cfg)
    _append_alert("supervisor_ops_pause", None, pause_entries=_ops_pause_status(py))
    _run_notifier(py)

    while True:
        phase = "ensure_executor_loop"
        _start_executor_loop(py)
        _append_alert("supervisor_phase", phase)
        _run_notifier(py)
        if enable_continuity:
            _run_py(py, ["-m", "tools.phase_e_continuity_check", "--write-alert"], timeout_sec=90)
            _run_notifier(py)

        now = time.time()
        if now >= next_fast_gate:
            phase = "fast_gate"
            _append_alert(
                "supervisor_fast_gate_start",
                "quick=%s" % ("true" if args.quick else "false"),
                pause_entries=_ops_pause_status(py),
            )
            rc = _run_fast_gate(root, py, bool(args.quick))
            skip_pause = str(os.environ.get("SKIP_AUTO_PAUSE_ON_VERIFY_FAIL", "") or "").strip().upper() in {"1", "TRUE", "YES"}
            if rc != 0:
                _append_alert("supervisor_fast_gate_end", "FAIL", exit_code=rc)
                if not skip_pause:
                    _run_py(py, ["-m", "tools.ops_pause", "on", "--reason", "supervisor_fast_gate_fail"])
            else:
                _append_alert("supervisor_fast_gate_end", "PASS", exit_code=0)
                if not skip_pause:
                    _run_py(py, ["-m", "tools.ops_pause", "off", "--reason", "supervisor_fast_gate_pass"])
            _run_notifier(py)
            next_fast_gate = time.time() + max(60, int(args.fast_gate_minutes) * 60)

        phase = "maintenance"
        rc = _run_py(py, ["-m", "tools.maintenance_retention"], timeout_sec=30 * 60)
        if rc != 0:
            _append_alert("supervisor_maintenance_fail", "exit_code=%s" % rc)
            _run_notifier(py)
            if args.once:
                raise SystemExit(rc)
            _sleep_with_heartbeat(backoff, "backoff_after_maintenance_fail")
            continue

        phase = "soak_start"
        _append_alert("supervisor_soak_start", args.soak_cfg)
        _run_notifier(py)
        rc = _run_py(py, ["-m", "tools.m6_soak_start"])
        if rc != 0:
            _append_alert("supervisor_soak_start_fail", "exit_code=%s" % rc)
            _run_notifier(py)
            if args.once:
                raise SystemExit(rc)
            _sleep_with_heartbeat(backoff, "backoff_after_soak_start_fail")
            continue

        phase = "m6_watch"
        _append_alert("supervisor_m6_watch_start", args.soak_cfg, interval_sec=args.watch_interval_sec)
        _run_notifier(py)
        rc = _run_py(py, ["-m", "tools.m6_watch", args.soak_cfg, str(int(args.watch_interval_sec))])
        if rc != 0:
            _append_alert("supervisor_m6_watch_end", "FAIL", exit_code=rc, cfg=args.soak_cfg)
            _run_notifier(py)
            # Skip auto pause if SKIP_AUTO_PAUSE_ON_VERIFY_FAIL=1 (useful for testnet testing)
            skip_pause = str(os.environ.get("SKIP_AUTO_PAUSE_ON_VERIFY_FAIL", "") or "").strip().upper() in {"1", "TRUE", "YES"}
            if not skip_pause:
                _run_py(py, ["-m", "tools.ops_pause", "on", "--reason", "supervisor_m6_watch_fail"])
            if args.once:
                raise SystemExit(rc)
            _sleep_with_heartbeat(backoff, "backoff_after_m6_watch_fail")
            continue

        _append_alert("supervisor_m6_watch_end", "PASS", exit_code=0, cfg=args.soak_cfg)
        _run_notifier(py)
        if args.once:
            return


if __name__ == "__main__":
    main()
