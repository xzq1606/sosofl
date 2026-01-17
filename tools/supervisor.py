import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _acquire_single_instance() -> bool:
    if os.name != "nt":
        return True
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, "Global\\QuantSoSoFl-Supervisor")
        if not handle:
            return True
        if ctypes.get_last_error() == 183:
            return False
        globals()["_supervisor_mutex_handle"] = handle
        return True
    except Exception:
        return True


def _append_alert(kind: str, note: str | None = None, **extra):
    try:
        Path("reports").mkdir(parents=True, exist_ok=True)
        run_id = None
        try:
            from tools.acceptance_run_registry import get_current_run_id

            run_id = get_current_run_id()
        except Exception:
            run_id = None
        payload = {"ts_ms": int(time.time() * 1000), "run_id": run_id, "kind": kind, "note": note}
        payload.update(extra)
        with Path("reports/alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _ops_pause_status(py: Path) -> bool | None:
    try:
        p = subprocess.run(
            [str(py), "tools\\ops_pause.py", "status"],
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


def _start_executor_loop(py: Path) -> None:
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
    os.environ["PYTHONPATH"] = str(root)
    py = root / ".venv" / "Scripts" / "python.exe"
    if not py.exists():
        _append_alert("missing_venv_python", str(py))
        raise SystemExit(13)

    if not _acquire_single_instance():
        return
    try:
        from tools.acceptance_run_registry import start_run

        start_run(profile=os.environ.get("ACCEPTANCE_PROFILE", "").strip())
    except Exception:
        pass

    if args.soak_mode == "2h" and not args.soak_cfg:
        args.soak_cfg = "configs\\m6_acceptance_2h.json"
    if args.soak_mode == "3h" and not args.soak_cfg:
        args.soak_cfg = "configs\\m6_acceptance.json"
    if args.soak_mode == "24h" and not args.soak_cfg:
        args.soak_cfg = "configs\\m6_acceptance_24h.json"

    next_fast_gate = 0.0
    backoff = max(30, int(args.backoff_sec_on_fail))
    phase = "init"
    _append_alert("supervisor_start", phase, soak_mode=args.soak_mode, soak_cfg=args.soak_cfg)
    _append_alert("supervisor_ops_pause", None, pause_entries=_ops_pause_status(py))

    while True:
        phase = "ensure_executor_loop"
        _start_executor_loop(py)
        _append_alert("supervisor_phase", phase)

        now = time.time()
        if now >= next_fast_gate:
            phase = "fast_gate"
            _append_alert(
                "supervisor_fast_gate_start",
                "quick=%s" % ("true" if args.quick else "false"),
                pause_entries=_ops_pause_status(py),
            )
            rc = _run_ps(
                root / "scripts" / "run_fast_gate.ps1",
                ["-Quick"] if args.quick else None,
                timeout_sec=45 * 60,
            )
            if rc != 0:
                _append_alert("supervisor_fast_gate_end", "FAIL", exit_code=rc)
                _run_py(py, ["tools\\ops_pause.py", "on"])
            else:
                _append_alert("supervisor_fast_gate_end", "PASS", exit_code=0)
            next_fast_gate = time.time() + max(60, int(args.fast_gate_minutes) * 60)

        phase = "maintenance"
        rc = _run_ps(root / "scripts" / "maintenance_retention.ps1", timeout_sec=30 * 60)
        if rc != 0:
            _append_alert("supervisor_maintenance_fail", "exit_code=%s" % rc)
            if args.once:
                raise SystemExit(rc)
            _sleep_with_heartbeat(backoff, "backoff_after_maintenance_fail")
            continue

        phase = "soak_start"
        _append_alert("supervisor_soak_start", args.soak_cfg)
        rc = _run_py(py, ["tools\\m6_soak_start.py"])
        if rc != 0:
            _append_alert("supervisor_soak_start_fail", "exit_code=%s" % rc)
            if args.once:
                raise SystemExit(rc)
            _sleep_with_heartbeat(backoff, "backoff_after_soak_start_fail")
            continue

        phase = "m6_watch"
        _append_alert("supervisor_m6_watch_start", args.soak_cfg, interval_sec=args.watch_interval_sec)
        rc = _run_py(py, ["tools\\m6_watch.py", args.soak_cfg, str(int(args.watch_interval_sec))])
        if rc != 0:
            _append_alert("supervisor_m6_watch_end", "FAIL", exit_code=rc, cfg=args.soak_cfg)
            _run_py(py, ["tools\\ops_pause.py", "on"])
            if args.once:
                raise SystemExit(rc)
            _sleep_with_heartbeat(backoff, "backoff_after_m6_watch_fail")
            continue

        _append_alert("supervisor_m6_watch_end", "PASS", exit_code=0, cfg=args.soak_cfg)
        if args.once:
            return


if __name__ == "__main__":
    main()
