import argparse
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _append_alert(kind: str, note: str | None = None, **extra):
    try:
        out = _output_root()
        out.mkdir(parents=True, exist_ok=True)
        payload = {"ts_ms": _utc_ms(), "kind": kind, "note": note}
        payload.update(extra)
        with (out / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _disk_free_gb(path: Path) -> float | None:
    try:
        import shutil

        total, used, free = shutil.disk_usage(str(path))
        return round(float(free) / float(1024**3), 2)
    except Exception:
        return None


def _remove_old_files(root: Path, cutoff: datetime) -> int:
    deleted = 0
    try:
        if not root.exists():
            return 0
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            try:
                mtime = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
            except Exception:
                continue
            if mtime >= cutoff:
                continue
            try:
                p.unlink(missing_ok=True)
                deleted += 1
            except Exception:
                continue
    except Exception:
        return deleted
    return deleted


def _remove_old_dirs(root: Path, cutoff: datetime) -> int:
    deleted = 0
    try:
        if not root.exists():
            return 0
        dirs = [p for p in root.iterdir() if p.is_dir()]
        dirs.sort(key=lambda p: p.stat().st_mtime, reverse=False)
        for d in dirs:
            try:
                mtime = datetime.fromtimestamp(d.stat().st_mtime, tz=timezone.utc)
            except Exception:
                continue
            if mtime >= cutoff:
                continue
            try:
                import shutil

                shutil.rmtree(d, ignore_errors=True)
                deleted += 1
            except Exception:
                continue
    except Exception:
        return deleted
    return deleted


def main():
    ap = argparse.ArgumentParser()
    # Support environment variable overrides for retention settings
    default_logs_days = int(os.environ.get("MAINTENANCE_LOGS_KEEP_DAYS", "14") or "14")
    default_inc_days = int(os.environ.get("MAINTENANCE_INCIDENTS_KEEP_DAYS", "30") or "30")
    default_min_free = float(os.environ.get("MAINTENANCE_MIN_FREE_GB", "10.0") or "10.0")
    ap.add_argument("--logs-keep-days", type=int, default=default_logs_days)
    ap.add_argument("--incidents-keep-days", type=int, default=default_inc_days)
    ap.add_argument("--min-free-gb", type=float, default=default_min_free)
    args = ap.parse_args()

    cwd = Path.cwd()
    free_gb = _disk_free_gb(cwd)
    if free_gb is not None and free_gb < float(args.min_free_gb):
        _append_alert("low_disk", f"free_gb={free_gb} min_gb={args.min_free_gb}")
        raise SystemExit(12)

    now = datetime.now(tz=timezone.utc)
    logs_cutoff = now - timedelta(days=max(0, int(args.logs_keep_days)))
    inc_cutoff = now - timedelta(days=max(0, int(args.incidents_keep_days)))

    deleted_logs = _remove_old_files(Path("logs"), logs_cutoff)
    deleted_inc = _remove_old_dirs(_output_root() / "incidents", inc_cutoff)
    _append_alert("maintenance_retention_ok", None, free_gb=free_gb, deleted_logs=deleted_logs, deleted_incidents=deleted_inc)


if __name__ == "__main__":
    main()
