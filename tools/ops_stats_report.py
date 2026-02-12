import argparse
import json
import time
from collections import Counter
from pathlib import Path

def _safe_int(x, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return default


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _load_jsonl(path: Path, limit: int = 200000) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    if len(lines) > limit:
        lines = lines[-limit:]
    out: list[dict] = []
    for ln in lines:
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _window_cutoff_ms(hours: float) -> int:
    return int(time.time() * 1000) - int(hours * 3600 * 1000)


def _alerts_stats(root: Path, hours: float) -> dict:
    cutoff_ms = _window_cutoff_ms(hours)
    rows = _load_jsonl(root / "alerts.jsonl", limit=20000)
    kind = Counter()
    status = Counter()
    recent = 0
    for a in rows:
        ts_ms = _safe_int(a.get("ts_ms", 0), 0)
        if ts_ms < cutoff_ms:
            continue
        recent += 1
        kind[str(a.get("kind", "UNKNOWN"))] += 1
        status[str(a.get("status", ""))] += 1
    return {"window_hours": hours, "rows": recent, "kinds": dict(kind.most_common(80)), "status": dict(status.most_common(40))}


def _risk_stats(root: Path, hours: float) -> dict:
    cutoff_ms = _window_cutoff_ms(hours)
    rows = _load_jsonl(root / "risk_events.jsonl", limit=200000)
    modes = Counter()
    reasons = Counter()
    recent = 0
    for r in rows:
        ts_ms = _safe_int(r.get("ts_ms", 0), 0)
        if ts_ms < cutoff_ms:
            continue
        recent += 1
        modes[str(r.get("new_mode", "UNKNOWN"))] += 1
        reasons[str(r.get("reason", "UNKNOWN"))] += 1
    only_reduce = int(modes.get("ONLY_REDUCE", 0))
    halt = int(modes.get("HALT", 0))
    return {
        "window_hours": hours,
        "rows": recent,
        "modes": dict(modes.most_common(20)),
        "reasons": dict(reasons.most_common(50)),
        "only_reduce_events": only_reduce,
        "halt_events": halt,
    }


def _acceptance_runs_stats(root: Path, window_days: int = 7) -> dict:
    base = root / "acceptance_runs"
    if not base.exists():
        return {"window_days": window_days, "runs": 0, "by_profile": {}, "by_status": {}, "latest": None}
    cutoff_ms = int(time.time() * 1000) - int(window_days * 86400 * 1000)
    by_profile = Counter()
    by_status = Counter()
    runs = []
    for p in base.glob("*/acceptance_run.json"):
        meta = _load_json(p)
        if not isinstance(meta, dict):
            continue
        ts = _safe_int(meta.get("ts_ms_start", 0), 0)
        if ts and ts < cutoff_ms:
            continue
        runs.append(meta)
        by_profile[str(meta.get("profile", "") or "UNKNOWN")] += 1
        by_status[str(meta.get("status", "") or "UNKNOWN")] += 1
    runs.sort(key=lambda x: _safe_int(x.get("ts_ms_start", 0), 0), reverse=True)
    latest = runs[0] if runs else None
    if isinstance(latest, dict):
        latest = {
            "run_id": latest.get("run_id"),
            "ts_ms_start": latest.get("ts_ms_start"),
            "ts_ms_end": latest.get("ts_ms_end"),
            "status": latest.get("status"),
            "profile": latest.get("profile"),
            "note": latest.get("note"),
        }
    return {"window_days": window_days, "runs": len(runs), "by_profile": dict(by_profile.most_common(50)), "by_status": dict(by_status.most_common(20)), "latest": latest}


def build_report(output_dir: str) -> dict:
    root = Path(output_dir)
    return {
        "ts_ms": int(time.time() * 1000),
        "output_dir": str(root).replace("\\", "/"),
        "alerts_2h": _alerts_stats(root, 2.0),
        "alerts_24h": _alerts_stats(root, 24.0),
        "risk_2h": _risk_stats(root, 2.0),
        "risk_24h": _risk_stats(root, 24.0),
        "acceptance_7d": _acceptance_runs_stats(root, window_days=7),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    args = ap.parse_args()
    if args.output_dir:
        out = str(args.output_dir).strip()
    else:
        try:
            from tools.runtime_env import get_output_dir

            out = get_output_dir()
        except Exception:
            out = "reports"
    out = out.replace("\\", "/").strip() or "reports"
    rep = build_report(out)
    p = Path(out) / "ops_stats_report.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {p.as_posix()}")


if __name__ == "__main__":
    main()
