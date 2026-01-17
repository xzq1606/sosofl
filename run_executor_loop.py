import os
import time

import run_executor


def _append_alert(obj: dict):
    try:
        import json
        from pathlib import Path

        Path("reports").mkdir(parents=True, exist_ok=True)
        with Path("reports/alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _acquire_single_instance():
    if os.name != "nt":
        return True
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE

        handle = kernel32.CreateMutexW(None, False, "Global\\QuantSoSoFl-ExecutorLoop")
        if not handle:
            return True
        if ctypes.get_last_error() == 183:
            return False
        globals()["_executor_loop_mutex_handle"] = handle
        return True
    except Exception:
        return True


def main():
    if not _acquire_single_instance():
        return
    loop_seconds = float(os.environ.get("LOOP_SECONDS", "15") or 15)
    max_loops = int(os.environ.get("MAX_LOOPS", "0") or 0)
    i = 0
    while True:
        t0 = time.time()
        try:
            run_executor.main()
        except KeyboardInterrupt:
            raise
        except SystemExit as e:
            _append_alert(
                {
                    "ts_ms": int(time.time() * 1000),
                    "kind": "executor_loop_iteration_failed",
                    "status": "ERROR",
                    "exit_code": getattr(e, "code", None),
                    "elapsed_ms": int((time.time() - t0) * 1000),
                }
            )
        except Exception as e:
            _append_alert(
                {
                    "ts_ms": int(time.time() * 1000),
                    "kind": "executor_loop_iteration_failed",
                    "status": "ERROR",
                    "error": str(e),
                    "elapsed_ms": int((time.time() - t0) * 1000),
                }
            )
        i += 1
        if max_loops > 0 and i >= max_loops:
            break
        time.sleep(max(0.1, loop_seconds))


if __name__ == "__main__":
    main()
