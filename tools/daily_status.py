import json
import os
import time
from collections import Counter
from pathlib import Path


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


def _load_json(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(_read_text(path))
    except Exception:
        return None


def _load_jsonl(path: Path, limit: int = 2000) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = _read_text(path).splitlines()
    except Exception:
        return []
    if len(lines) > limit:
        lines = lines[-limit:]
    out: list[dict] = []
    for ln in lines:
        if ln.startswith("\ufeff"):
            ln = ln.lstrip("\ufeff")
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _latest_incident_dir() -> str | None:
    base = Path("reports/incidents")
    if not base.exists():
        return None
    dirs = [p for p in base.iterdir() if p.is_dir()]
    if not dirs:
        return None
    dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return str(dirs[0]).replace("\\", "/")


def _disk_free_gb() -> float | None:
    try:
        total, used, free = shutil.disk_usage(os.getcwd())
        return round(free / (1024**3), 2)
    except Exception:
        return None


def _alerts_stats(hours: float = 24.0) -> dict:
    now_ms = int(time.time() * 1000)
    cutoff_ms = now_ms - int(hours * 3600 * 1000)
    alerts = _load_jsonl(Path("reports/alerts.jsonl"), limit=20000)
    recent = []
    for a in alerts:
        try:
            ts_ms = int(a.get("ts_ms", 0) or 0)
        except Exception:
            ts_ms = 0
        if ts_ms >= cutoff_ms:
            recent.append(a)
    kind = Counter()
    status = Counter()
    for a in recent:
        kind[str(a.get("kind", "UNKNOWN"))] += 1
        status[str(a.get("status", ""))] += 1
    return {
        "window_hours": hours,
        "rows": len(recent),
        "kinds": dict(kind.most_common(50)),
        "status": dict(status.most_common(20)),
    }


def main():
    now_ms = int(time.time() * 1000)
    m6 = _load_json(Path("reports/m6_auto_verify.json"))
    latest_manifest = None
    runs = Path("reports/runs")
    if runs.exists():
        manifests = sorted(runs.glob("*/manifest.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if manifests:
            latest_manifest = str(manifests[0]).replace("\\", "/")

    status = {
        "ts_ms": now_ms,
        "latest_manifest": latest_manifest,
        "latest_incident_dir": _latest_incident_dir(),
        "m6_auto_verify": m6 if isinstance(m6, dict) else None,
        "alerts_24h": _alerts_stats(24.0),
        "disk_free_gb": None,
    }

    try:
        import shutil

        status["disk_free_gb"] = _disk_free_gb()
    except Exception:
        pass

    Path("reports").mkdir(parents=True, exist_ok=True)
    Path("reports/daily_status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    print("WROTE reports/daily_status.json")


if __name__ == "__main__":
    main()

