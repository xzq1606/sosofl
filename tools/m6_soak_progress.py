import json
import os
import sys
import time
from pathlib import Path


def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")


def _load_json(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _tail_jsonl_ts(path: Path, start_ms: int, max_lines: int = 20000) -> list[int]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return []
    if len(lines) > max_lines:
        lines = lines[-max_lines:]
    out: list[int] = []
    for ln in lines:
        try:
            d = json.loads(ln)
            ts = int(d.get("ts_ms", 0) or 0)
        except Exception:
            continue
        if ts >= start_ms:
            out.append(ts)
    out.sort()
    return out


def _fmt_hms(ms: int) -> str:
    if ms <= 0:
        return "0s"
    s = int(ms // 1000)
    h = s // 3600
    m = (s % 3600) // 60
    sec = s % 60
    if h > 0:
        return f"{h}h{m:02d}m"
    if m > 0:
        return f"{m}m{sec:02d}s"
    return f"{sec}s"


def main(cfg_path: str = "configs/m6_acceptance.json"):
    cfg = _load_json(Path(cfg_path)) or {}
    min_hours_covered = float(cfg.get("min_hours_covered", 3) or 3)
    window_hours = float(cfg.get("window_hours", 6) or 6)
    need_ms = int(min_hours_covered * 3600 * 1000)

    now_ms = int(time.time() * 1000)
    start_ms = now_ms - int(window_hours * 3600 * 1000)
    out_root = _output_root()
    start_marker = _load_json(out_root / "m6_soak_start.json")
    if isinstance(start_marker, dict) and "ts_ms" in start_marker:
        try:
            start_ms = max(start_ms, int(start_marker.get("ts_ms") or 0))
        except Exception:
            pass

    ts_list = _tail_jsonl_ts(out_root / "live_pnl_snapshot.jsonl", start_ms=start_ms)
    if len(ts_list) < 2:
        raise SystemExit("M6_PROGRESS NO-DATA: need at least 2 snapshots after start")
    covered_ms = int(ts_list[-1]) - int(ts_list[0])
    remain_ms = max(0, need_ms - covered_ms)
    pct = (covered_ms / need_ms) if need_ms > 0 else 0.0
    pct100 = max(0.0, min(100.0, pct * 100.0))

    marks = [20, 40, 60, 80, 100]
    reached = [m for m in marks if pct100 >= m]
    next_mark = next((m for m in marks if pct100 < m), None)

    print(
        "M6_PROGRESS",
        f"cfg={cfg_path}",
        f"covered={_fmt_hms(covered_ms)}",
        f"need={_fmt_hms(need_ms)}",
        f"pct={pct100:.2f}%",
        f"remain={_fmt_hms(remain_ms)}",
        f"reached={reached or '[]'}",
        f"next={next_mark if next_mark is not None else 'DONE'}",
    )


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "configs/m6_acceptance.json")
