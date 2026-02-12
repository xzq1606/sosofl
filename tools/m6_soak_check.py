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


def _tail_jsonl(path: Path, max_lines: int = 20000):
    if not path.exists():
        return []
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            if size <= 0:
                return []
            buf = b""
            pos = size
            lines: list[bytes] = []
            while pos > 0 and len(lines) <= max_lines:
                read_size = min(64 * 1024, pos)
                pos -= read_size
                f.seek(pos, 0)
                chunk = f.read(read_size)
                buf = chunk + buf
                parts = buf.split(b"\n")
                buf = parts[0]
                tail = parts[1:]
                for b in reversed(tail):
                    if b.strip():
                        lines.append(b)
                    if len(lines) >= max_lines:
                        break
            lines = list(reversed(lines[:max_lines]))
    except Exception:
        return []
    out = []
    for b in lines:
        try:
            ln = b.decode("utf-8", errors="ignore")
            out.append(json.loads(ln))
        except Exception:
            continue
    return out


def _load_profile(name: str) -> dict:
    try:
        from tools.runtime_env import load_profile

        return load_profile(name)
    except Exception:
        return {}


def main(cfg_path: str = "configs/m6_acceptance.json"):
    cfg = _load_json(Path(cfg_path)) or {}
    window_hours = float(cfg.get("window_hours", 6) or 6)
    min_hours_covered = float(cfg.get("min_hours_covered", 3) or 3)
    max_gap_sec = float(cfg.get("max_snapshot_gap_sec", 180) or 180)
    require_recon = set([str(x).upper() for x in (cfg.get("require_recon_severity", ["OK"]) or [])])
    try:
        raw_max_only_reduce = cfg.get("max_only_reduce_events", 5)
        max_only_reduce = int(5 if raw_max_only_reduce is None else raw_max_only_reduce)
    except Exception:
        max_only_reduce = 5
    disallow_halt = bool(cfg.get("disallow_halt", True))
    ignore_only_reduce_reason_substrings = [
        str(x).upper()
        for x in (cfg.get("ignore_only_reduce_reason_substrings", ["FORCED"]) or [])
        if str(x).strip()
    ]

    now_ms = int(time.time() * 1000)
    end_ms = now_ms
    start_ms = now_ms - int(window_hours * 3600 * 1000)
    out_root = _output_root()
    start_marker = _load_json(out_root / "m6_soak_start.json")
    if isinstance(start_marker, dict) and "ts_ms" in start_marker:
        try:
            start_ms = max(start_ms, int(start_marker.get("ts_ms") or 0))
        except Exception:
            pass
    end_marker = _load_json(out_root / "m6_soak_end.json")
    if isinstance(end_marker, dict) and "ts_ms" in end_marker:
        try:
            end_ms = min(end_ms, int(end_marker.get("ts_ms") or end_ms))
        except Exception:
            pass

    snaps = _tail_jsonl(out_root / "live_pnl_snapshot.jsonl")
    snaps = [
        s
        for s in snaps
        if isinstance(s, dict)
        and start_ms <= int(s.get("ts_ms", 0) or 0) <= end_ms
    ]
    snaps.sort(key=lambda x: int(x.get("ts_ms", 0) or 0))
    if len(snaps) < 2:
        raise SystemExit("M6_SOAK NO-GO: insufficient snapshots in window")

    covered_ms = int(snaps[-1]["ts_ms"]) - int(snaps[0]["ts_ms"])
    if covered_ms < int(min_hours_covered * 3600 * 1000):
        raise SystemExit(f"M6_SOAK NO-GO: covered_ms={covered_ms} need_ms={int(min_hours_covered*3600*1000)}")

    gaps = []
    for a, b in zip(snaps, snaps[1:]):
        dt = int(b["ts_ms"]) - int(a["ts_ms"])
        gaps.append(dt)
    max_gap_ms = max(gaps) if gaps else 0
    if max_gap_ms > int(max_gap_sec * 1000):
        raise SystemExit(f"M6_SOAK NO-GO: max_gap_ms={max_gap_ms} cap_ms={int(max_gap_sec*1000)}")

    recon = _tail_jsonl(out_root / "reconciliation_report.jsonl")
    recon = [
        r
        for r in recon
        if isinstance(r, dict) and start_ms <= int(r.get("ts_ms", 0) or 0) <= end_ms
    ]
    if recon:
        last_sev = str(recon[-1].get("severity", "")).upper()
        if last_sev not in require_recon:
            raise SystemExit(f"M6_SOAK NO-GO: last_recon_severity={last_sev} allowed={sorted(require_recon)}")

    risk = _tail_jsonl(out_root / "risk_events.jsonl")
    risk = [
        r
        for r in risk
        if isinstance(r, dict) and start_ms <= int(r.get("ts_ms", 0) or 0) <= end_ms
    ]
    only_reduce_raw = [r for r in risk if str(r.get("new_mode", "")).upper() == "ONLY_REDUCE"]
    only_reduce_ignored = []
    if ignore_only_reduce_reason_substrings:
        for r in only_reduce_raw:
            reason = str(r.get("reason", "") or "")
            up = reason.upper()
            if any(s in up for s in ignore_only_reduce_reason_substrings):
                only_reduce_ignored.append(r)
    ignored_ids = set(id(r) for r in only_reduce_ignored)
    only_reduce = [r for r in only_reduce_raw if id(r) not in ignored_ids]
    halt = [r for r in risk if str(r.get("new_mode", "")).upper() == "HALT"]
    if len(only_reduce) > max_only_reduce:
        raise SystemExit(f"M6_SOAK NO-GO: only_reduce_events={len(only_reduce)} cap={max_only_reduce}")
    if disallow_halt and halt:
        raise SystemExit("M6_SOAK NO-GO: HALT events present in window")

    out = {
        "ts_ms": now_ms,
        "cfg_path": cfg_path,
        "window_hours": window_hours,
        "min_hours_covered": min_hours_covered,
        "max_snapshot_gap_sec": max_gap_sec,
        "start_ms": start_ms,
        "end_ms": end_ms,
        "snapshots": {"count": len(snaps), "covered_ms": covered_ms, "max_gap_ms": max_gap_ms},
        "last_recon_severity": str(recon[-1].get("severity", "")).upper() if recon else None,
        "risk": {
            "only_reduce_events_raw": len(only_reduce_raw),
            "only_reduce_events_ignored": len(only_reduce_ignored),
            "only_reduce_events": len(only_reduce),
            "halt_events": len(halt),
            "ignore_only_reduce_reason_substrings": ignore_only_reduce_reason_substrings,
        },
        "status": "PASS",
    }
    out_root.mkdir(parents=True, exist_ok=True)
    (out_root / "m6_soak_report.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("M6_SOAK PASS")


if __name__ == "__main__":
    argv = sys.argv[1:]
    profile = None
    if "--profile" in argv:
        i = argv.index("--profile")
        if i + 1 < len(argv):
            profile = argv[i + 1]
    if profile is None:
        profile = os.environ.get("ACCEPTANCE_PROFILE", "").strip() or None
    cfg = None
    for a in argv:
        if a and not str(a).startswith("-"):
            cfg = a
            break
    if profile:
        prof = _load_profile(profile)
        cfg = str(prof.get("m6_cfg") or "").strip() or cfg
    main(cfg or "configs/m6_acceptance.json")
