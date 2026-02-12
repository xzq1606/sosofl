from __future__ import annotations

import argparse
import json
import time
from collections import Counter
from pathlib import Path

from tools.runtime_env import get_output_dir


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(_read_text(path))
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def _safe_int(x: object, default: int = 0) -> int:
    try:
        return int(float(x)) if isinstance(x, (int, float)) else int(str(x).strip())
    except Exception:
        return int(default)


def _tail_lines(path: Path, max_lines: int) -> list[str]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return []
    return lines[-max_lines:] if len(lines) > max_lines else lines


def _tail_jsonl(path: Path, max_lines: int) -> list[dict]:
    rows: list[dict] = []
    for ln in _tail_lines(path, max_lines=max_lines):
        s = (ln or "").strip()
        if not s:
            continue
        if s.startswith("\ufeff"):
            s = s.lstrip("\ufeff")
        try:
            obj = json.loads(s)
        except Exception:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def _latest_jsonl_obj(path: Path, *, max_lines: int) -> dict | None:
    rows = _tail_jsonl(path, max_lines=max_lines)
    best = None
    best_ts = 0
    for r in rows:
        ts = _safe_int(r.get("ts_ms", 0), 0)
        if ts >= best_ts:
            best_ts = ts
            best = r
    return best


def _events_in_window(path: Path, *, start_ts_ms: int, max_lines: int) -> list[dict]:
    rows = _tail_jsonl(path, max_lines=max_lines)
    out: list[dict] = []
    for r in rows:
        ts = _safe_int(r.get("ts_ms", 0), 0)
        if ts <= 0 or ts < int(start_ts_ms):
            continue
        out.append(r)
    return out


def build_soft_gate_report(
    out_root: Path,
    *,
    window_hours: int,
    stats_window_hours: int,
) -> dict:
    out_root = Path(out_root).resolve()
    now = _now_ms()
    start_ms = now - int(max(1, int(window_hours))) * 3600 * 1000
    stats_start_ms = now - int(max(1, int(stats_window_hours))) * 3600 * 1000

    recon_last = _latest_jsonl_obj(out_root / "reconciliation_report.jsonl", max_lines=800)
    recon_ok = bool((recon_last or {}).get("ok", False)) if isinstance(recon_last, dict) else None
    recon_ts = _safe_int((recon_last or {}).get("ts_ms", 0), 0) if isinstance(recon_last, dict) else 0

    risk_tail = _events_in_window(out_root / "risk_events.jsonl", start_ts_ms=start_ms, max_lines=2000)
    only_reduce_seen = any(str(r.get("new_mode", "")).upper() == "ONLY_REDUCE" for r in risk_tail if isinstance(r, dict))

    execq = _read_json(out_root / "exec_quality_redline_report.json")
    execq_ok = bool(execq.get("ok", False)) if execq else None
    execq_ts = _safe_int(execq.get("ts_ms", 0), 0) if execq else 0

    cost = _read_json(out_root / "cost_deviation_redline_report.json")
    cost_ok = bool(cost.get("ok", False)) if cost else None
    cost_ts = _safe_int(cost.get("ts_ms", 0), 0) if cost else 0

    would_block: list[str] = []
    if recon_ok is False:
        would_block.append("reconciliation_fail")
    if only_reduce_seen:
        would_block.append("only_reduce_seen")
    if execq_ok is False:
        would_block.append("exec_quality_redline_fail")
    if cost_ok is False:
        would_block.append("cost_deviation_redline_fail")

    events_path = out_root / "soft_gate_events.jsonl"
    events = _events_in_window(events_path, start_ts_ms=stats_start_ms, max_lines=4000)
    cnt = Counter()
    total = 0
    for e in events:
        total += 1
        codes = e.get("would_block", [])
        if isinstance(codes, list):
            for c in codes:
                s = str(c or "").strip()
                if s:
                    cnt[s] += 1

    trigger_rates = {k: (float(v) / float(total) if total > 0 else 0.0) for k, v in cnt.items()}
    base_hard = {"reconciliation_fail", "only_reduce_seen"}
    rare_hard = {k for k, r in trigger_rates.items() if total >= 20 and float(r) <= 0.10}
    suggest_hard = sorted(list(base_hard | rare_hard))

    return {
        "schema": "phase_e_soft_gate_report_v1",
        "ts_ms": now,
        "output_dir": out_root.as_posix(),
        "mode": "soft",
        "window": {"hours": int(window_hours), "start_ts_ms": int(start_ms), "end_ts_ms": int(now)},
        "checks": {
            "reconciliation": {"last_ts_ms": recon_ts or None, "ok": recon_ok},
            "only_reduce": {"seen_in_window": bool(only_reduce_seen), "window_hours": int(window_hours)},
            "exec_quality_redline": {"ts_ms": execq_ts or None, "ok": execq_ok},
            "cost_deviation_redline": {"ts_ms": cost_ts or None, "ok": cost_ok},
        },
        "would_block": would_block,
        "stats": {
            "window_hours": int(stats_window_hours),
            "events": int(total),
            "would_block_counts": dict(cnt),
            "would_block_trigger_rates": trigger_rates,
            "suggest_hard_gates": suggest_hard,
            "suggest_hard_gates_heuristic": {"always": sorted(list(base_hard)), "rare_trigger_rate_cap": 0.10, "min_events": 20},
        },
        "refs": {
            "reconciliation_report": (out_root / "reconciliation_report.jsonl").as_posix(),
            "risk_events": (out_root / "risk_events.jsonl").as_posix(),
            "exec_quality_redline_report": (out_root / "exec_quality_redline_report.json").as_posix(),
            "cost_deviation_redline_report": (out_root / "cost_deviation_redline_report.json").as_posix(),
            "soft_gate_events": events_path.as_posix(),
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--window-hours", type=int, default=24)
    ap.add_argument("--stats-window-hours", type=int, default=24 * 14)
    ap.add_argument("--write", default="")
    ap.add_argument("--append-events", action="store_true")
    args = ap.parse_args(argv)

    out_root = Path(str(args.output_dir or get_output_dir())).resolve()
    rep = build_soft_gate_report(out_root, window_hours=int(args.window_hours), stats_window_hours=int(args.stats_window_hours))

    out = str(args.write or "").strip() or str(out_root / "phase_e_soft_gate_report.json")
    out_path = Path(out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(out_path.as_posix())

    if bool(args.append_events):
        ev_path = out_root / "soft_gate_events.jsonl"
        ev_path.parent.mkdir(parents=True, exist_ok=True)
        ev = {"ts_ms": rep.get("ts_ms"), "mode": "soft", "would_block": rep.get("would_block", [])}
        with ev_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
