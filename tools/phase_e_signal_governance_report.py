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


def _load_jsonl(path: Path, limit: int = 500000) -> list[dict]:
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


def _cutoff_ms(days: int) -> int:
    return int(time.time() * 1000) - int(days * 86400 * 1000)


def _signal_name_list(rows: list[dict]) -> list[str]:
    names = set()
    for r in rows:
        sigs = r.get("signals", {}) if isinstance(r.get("signals", {}), dict) else {}
        for k in sigs.keys():
            if isinstance(k, str) and k.strip():
                names.add(k.strip())
    return sorted(names)


def _streak_stats(points: list[tuple[int, str]]) -> dict:
    if not points:
        return {"non_ok_streaks": 0, "non_ok_total_sec": 0, "non_ok_median_sec": None, "non_ok_p90_sec": None}
    points.sort(key=lambda x: x[0])
    durs: list[int] = []
    start_ts: int | None = None
    for ts, cat in points:
        if cat != "OK":
            if start_ts is None:
                start_ts = ts
        else:
            if start_ts is not None:
                durs.append(int(max(0, (ts - start_ts) // 1000)))
                start_ts = None
    if start_ts is not None:
        durs.append(int(max(0, (points[-1][0] - start_ts) // 1000)))
    if not durs:
        return {"non_ok_streaks": 0, "non_ok_total_sec": 0, "non_ok_median_sec": None, "non_ok_p90_sec": None}
    durs_sorted = sorted(durs)
    n = len(durs_sorted)
    median = durs_sorted[n // 2] if (n % 2 == 1) else int((durs_sorted[n // 2 - 1] + durs_sorted[n // 2]) / 2)
    p90 = durs_sorted[min(n - 1, int((n - 1) * 0.9))]
    return {"non_ok_streaks": n, "non_ok_total_sec": int(sum(durs_sorted)), "non_ok_median_sec": int(median), "non_ok_p90_sec": int(p90)}


def build_report(output_dir: str, *, window_days: int = 14) -> dict:
    root = Path(output_dir)
    rows = _load_jsonl(root / "decision_bundle_events.jsonl", limit=200000)
    cutoff_ms = _cutoff_ms(int(window_days))
    rows = [r for r in rows if _safe_int(r.get("ts_ms", 0), 0) >= cutoff_ms]
    names = _signal_name_list(rows)

    per_signal: dict[str, dict] = {}
    for name in names:
        cats = Counter()
        ok_count = 0
        non_ok_count = 0
        pts: list[tuple[int, str]] = []
        for r in rows:
            ts = _safe_int(r.get("ts_ms", 0), 0)
            sig = (r.get("signals", {}) or {}).get(name, None) if isinstance(r.get("signals", {}), dict) else None
            if not isinstance(sig, dict):
                continue
            cat = str(sig.get("category", "UNKNOWN") or "UNKNOWN").strip().upper() or "UNKNOWN"
            ok = sig.get("ok", None)
            cats[cat] += 1
            if ok is True:
                ok_count += 1
            elif ok is False:
                non_ok_count += 1
            pts.append((ts, cat))
        streak = _streak_stats(pts)
        denom = max(1, ok_count + non_ok_count)
        per_signal[name] = {
            "rows": int(sum(cats.values())),
            "ok_rows": int(ok_count),
            "non_ok_rows": int(non_ok_count),
            "non_ok_rate": float(non_ok_count) / float(denom),
            "by_category": dict(cats.most_common(20)),
            **streak,
        }

    decision = Counter()
    action = Counter()
    for r in rows:
        decision[str(r.get("decision", "UNKNOWN"))] += 1
        action[str(r.get("action", "UNKNOWN"))] += 1

    return {
        "ts_ms": int(time.time() * 1000),
        "output_dir": str(root).replace("\\", "/"),
        "window_days": int(window_days),
        "rows": len(rows),
        "decisions": dict(decision.most_common(20)),
        "actions": dict(action.most_common(20)),
        "signals": per_signal,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--window-days", type=int, default=14)
    args = ap.parse_args()
    out = str(args.output_dir or "").strip()
    if not out:
        try:
            from tools.runtime_env import get_output_dir

            out = get_output_dir()
        except Exception:
            out = "reports"
    out = out.replace("\\", "/").strip() or "reports"

    rep = build_report(out, window_days=int(args.window_days))
    p = Path(out) / "signal_governance_report.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {p.as_posix()}")


if __name__ == "__main__":
    main()

