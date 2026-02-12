import os
import time
from pathlib import Path


def _write_lock_payload(fd, payload: str):
    try:
        fd.seek(0)
        fd.truncate(0)
        fd.write(payload)
        fd.flush()
    except Exception:
        pass


def try_acquire_flock(lock_path: Path, payload: str) -> tuple[bool, str]:
    try:
        import fcntl

        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = open(lock_path, "a+", encoding="utf-8")
        try:
            fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            try:
                fd.close()
            except Exception:
                pass
            return False, "HELD"
        _write_lock_payload(fd, payload)
        globals()["_lock_fd_" + str(lock_path)] = fd
        return True, "ACQUIRED"
    except Exception:
        return False, "ERROR"


def try_check_flock_held(lock_path: Path) -> tuple[bool, str]:
    try:
        import fcntl

        if not lock_path.exists():
            return False, "MISSING"
        with open(lock_path, "a+", encoding="utf-8") as fd:
            try:
                fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fd.fileno(), fcntl.LOCK_UN)
                return False, "FREE"
            except BlockingIOError:
                return True, "HELD"
    except Exception:
        if lock_path.exists():
            return True, "UNKNOWN_HELD"
        return False, "MISSING"


def try_acquire_windows_mutex(name: str) -> tuple[bool, str]:
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, name)
        if not handle:
            return False, "ERROR"
        if ctypes.get_last_error() == 183:
            return False, "HELD"
        globals()["_mutex_handle_" + name] = handle
        return True, "ACQUIRED"
    except Exception:
        return False, "ERROR"


def lock_payload_json(pid: int | None = None, cwd: str | None = None) -> str:
    try:
        import json

        payload = {
            "pid": int(pid or os.getpid()),
            "ts_ms": int(time.time() * 1000),
            "cwd": str(cwd or Path.cwd()).replace("\\", "/"),
        }
        return json.dumps(payload, ensure_ascii=False) + "\n"
    except Exception:
        return f"{int(pid or os.getpid())}\n"

