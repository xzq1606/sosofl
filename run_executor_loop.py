import os
import time


# 日志轮转阈值（默认 500MB）
_ROTATE_THRESHOLD_MB = int(os.environ.get("ROTATE_THRESHOLD_MB", "500") or 500)
_ROTATE_CHECK_INTERVAL = 50  # 每 50 次循环检查一次


def _rotate_large_logs(output_dir: str, threshold_mb: int = 500) -> list[dict]:
    """检查并轮转超过阈值的日志文件"""
    try:
        import gzip
        from pathlib import Path

        rotated = []
        targets = ["executor_events.jsonl", "alerts.jsonl", "risk_events.jsonl", "live_pnl_snapshot.jsonl"]
        threshold_bytes = threshold_mb * 1024 * 1024

        for name in targets:
            path = Path(output_dir) / name
            if not path.exists():
                continue
            try:
                size = path.stat().st_size
                if size < threshold_bytes:
                    continue

                # 生成轮转文件名
                ts = time.strftime("%Y%m%d%H%M%S", time.gmtime())
                stem = path.stem
                rotated_name = f"{stem}.{ts}.jsonl"
                rotated_path = path.with_name(rotated_name)

                # 重命名
                path.rename(rotated_path)

                # 压缩
                gz_path = rotated_path.with_suffix(".jsonl.gz")
                with rotated_path.open("rb") as f_in:
                    with gzip.open(gz_path, "wb") as f_out:
                        f_out.writelines(f_in)
                rotated_path.unlink(missing_ok=True)

                rotated.append({
                    "file": name,
                    "original_size_mb": round(size / 1024 / 1024, 2),
                    "compressed_path": str(gz_path),
                })
            except Exception:
                continue

        return rotated
    except Exception:
        return []


def _append_alert(obj: dict):
    try:
        import json
        from pathlib import Path

        try:
            from tools.runtime_env import get_output_dir

            output_dir = get_output_dir()
        except Exception:
            output_dir = str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        with (Path(output_dir) / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if os.name == "nt":
            import subprocess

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


def _compute_sleep_and_next_deadline(next_deadline: float, now: float, loop_seconds: float) -> tuple[float, float]:
    sleep_sec = next_deadline - now
    if sleep_sec > 0:
        return sleep_sec, next_deadline
    return 0.0, now


def _acquire_file_lock() -> bool:
    try:
        from pathlib import Path
        from tools.runtime_env import get_lock_dir
        from tools.single_instance import lock_payload_json, try_acquire_flock

        lock_dir = get_lock_dir()
        p = Path(lock_dir) / "executor_loop.lock"
        if os.name != "nt":
            ok, reason = try_acquire_flock(p, lock_payload_json())
            return ok
        return True
    except Exception:
        return False


def _acquire_single_instance():
    try:
        if os.name != "nt":
            return _acquire_file_lock()
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE

        handle = kernel32.CreateMutexW(None, False, "Global\\QuantSoSoFl-ExecutorLoop")
        if not handle:
            return False
        if ctypes.get_last_error() == 183:
            return False
        globals()["_executor_loop_mutex_handle"] = handle
        return True
    except Exception:
        return False


def main():
    if not _acquire_single_instance():
        _append_alert(
            {
                "ts_ms": int(time.time() * 1000),
                "kind": "executor_loop_single_instance_denied",
                "status": "SKIP",
            }
        )
        return
    import run_executor

    try:
        loop_seconds = float(os.environ.get("LOOP_SECONDS", "15") or 15)
    except Exception:
        loop_seconds = 15.0
    loop_seconds = max(0.1, loop_seconds)
    max_loops = int(os.environ.get("MAX_LOOPS", "0") or 0)
    i = 0
    next_deadline = time.monotonic()

    # 获取 output_dir 用于轮转检查
    try:
        from tools.runtime_env import get_output_dir
        output_dir = get_output_dir()
    except Exception:
        output_dir = str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"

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

        # 定期检查并轮转大日志文件
        if i % _ROTATE_CHECK_INTERVAL == 0:
            rotated = _rotate_large_logs(output_dir, _ROTATE_THRESHOLD_MB)
            if rotated:
                _append_alert({
                    "ts_ms": int(time.time() * 1000),
                    "kind": "log_rotated",
                    "status": "OK",
                    "rotated": rotated,
                })

        if max_loops > 0 and i >= max_loops:
            break
        next_deadline += loop_seconds
        now = time.monotonic()
        sleep_sec, next_deadline = _compute_sleep_and_next_deadline(next_deadline, now, loop_seconds)
        if sleep_sec > 0:
            time.sleep(sleep_sec)


if __name__ == "__main__":
    main()
