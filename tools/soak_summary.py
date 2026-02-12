import argparse
import json
import os
import sys
import time
from pathlib import Path


def _output_root(output_dir: str | None) -> Path:
    if output_dir:
        return Path(output_dir)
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


def _tail_jsonl(path: Path, max_lines: int = 200000):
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
                read_size = min(256 * 1024, pos)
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
            if buf.strip() and len(lines) < max_lines:
                lines.insert(0, buf)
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


def _window_ms(cfg: dict, out_root: Path) -> tuple[int, int, int]:
    now_ms = int(time.time() * 1000)
    window_hours = float(cfg.get("window_hours", 6) or 6)
    end_ms = now_ms
    start_ms = now_ms - int(window_hours * 3600 * 1000)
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
    return now_ms, start_ms, end_ms


def _count_risk_durations(events: list[dict]) -> dict:
    items = []
    for e in events:
        if not isinstance(e, dict):
            continue
        ts = int(e.get("ts_ms", 0) or 0)
        mode = str(e.get("new_mode", "") or "").upper()
        if ts > 0 and mode:
            items.append((ts, mode))
    items.sort(key=lambda x: x[0])
    by_mode_ms: dict[str, int] = {}
    for (t0, m0), (t1, _) in zip(items, items[1:]):
        by_mode_ms[m0] = by_mode_ms.get(m0, 0) + max(0, int(t1) - int(t0))
    return by_mode_ms


def _err_has_2013(obj: dict) -> bool:
    for k in ("error", "result", "note"):
        v = obj.get(k, None)
        if v is None:
            continue
        s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
        up = s.upper()
        if "-2013" in up or "ORDER DOES NOT EXIST" in up:
            return True
    return False


def _quantile(sorted_x: list[float], q: float) -> float | None:
    if not sorted_x:
        return None
    q = max(0.0, min(1.0, float(q)))
    if len(sorted_x) == 1:
        return float(sorted_x[0])
    i = int(round((len(sorted_x) - 1) * q))
    i = max(0, min(len(sorted_x) - 1, i))
    return float(sorted_x[i])


def _time_skew_summary(exec_events: list[dict]) -> dict:
    samples = []
    for e in exec_events:
        if not (isinstance(e, dict) and str(e.get("kind", "") or "") == "TIME_SKEW_SAMPLE"):
            continue
        v = e.get("exchange_skew_ms", None)
        if v is None:
            continue
        try:
            skew = float(v)
        except Exception:
            continue
        samples.append({"ts_ms": int(e.get("ts_ms", 0) or 0), "skew_ms": float(skew)})
    if not samples:
        return {"count": 0}
    xs = sorted([float(x["skew_ms"]) for x in samples])
    abs_xs = sorted([abs(float(x)) for x in xs])
    warn_ms = None
    only_reduce_ms = None
    halt_ms = None
    for e in reversed(exec_events):
        if not (isinstance(e, dict) and str(e.get("kind", "") or "") == "TIME_SKEW_SAMPLE"):
            continue
        try:
            warn_ms = int(float(e.get("time_skew_warn_ms", 0) or 0)) or None
        except Exception:
            warn_ms = None
        try:
            only_reduce_ms = int(float(e.get("time_skew_only_reduce_ms", 0) or 0)) or None
        except Exception:
            only_reduce_ms = None
        try:
            halt_ms = int(float(e.get("time_skew_halt_ms", 0) or 0)) or None
        except Exception:
            halt_ms = None
        break
    warn_ms = warn_ms if warn_ms is not None else 500
    only_reduce_ms = only_reduce_ms if only_reduce_ms is not None else 900
    halt_ms = halt_ms if halt_ms is not None else 1500
    warn_exceeded = sum(1 for x in abs_xs if x > float(warn_ms))
    only_reduce_exceeded = sum(1 for x in abs_xs if x > float(only_reduce_ms))
    halt_exceeded = sum(1 for x in abs_xs if x > float(halt_ms))
    return {
        "count": len(xs),
        "skew_ms": {
            "p50": _quantile(xs, 0.50),
            "p95": _quantile(xs, 0.95),
            "min": float(xs[0]),
            "max": float(xs[-1]),
        },
        "abs_skew_ms": {
            "p50": _quantile(abs_xs, 0.50),
            "p95": _quantile(abs_xs, 0.95),
            "max": float(abs_xs[-1]),
        },
        "thresholds_ms": {"warn": int(warn_ms), "only_reduce": int(only_reduce_ms), "halt": int(halt_ms)},
        "exceeded": {"warn": warn_exceeded, "only_reduce": only_reduce_exceeded, "halt": halt_exceeded},
    }


def generate_soak_summary(out_root: Path, cfg: dict, cfg_path: str) -> dict:
    now_ms, start_ms, end_ms = _window_ms(cfg, out_root)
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

    risk = _tail_jsonl(out_root / "risk_events.jsonl")
    risk = [r for r in risk if isinstance(r, dict) and start_ms <= int(r.get("ts_ms", 0) or 0) <= end_ms]
    only_reduce_raw = [r for r in risk if str(r.get("new_mode", "")).upper() == "ONLY_REDUCE"]
    only_reduce_ignored = []
    if ignore_only_reduce_reason_substrings:
        for r in only_reduce_raw:
            reason = str(r.get("reason", "") or "")
            up = reason.upper()
            if any(s in up for s in ignore_only_reduce_reason_substrings):
                only_reduce_ignored.append(r)
    ignored_ids = set(id(r) for r in only_reduce_ignored)
    only_reduce_effective = [r for r in only_reduce_raw if id(r) not in ignored_ids]
    ignored_reasons = {}
    for r in only_reduce_ignored:
        reason = str(r.get("reason", "") or "")
        ignored_reasons[reason] = int(ignored_reasons.get(reason, 0)) + 1
    halt = [r for r in risk if str(r.get("new_mode", "")).upper() == "HALT"]
    risk_durations_ms = _count_risk_durations(risk)

    recon = _tail_jsonl(out_root / "reconciliation_report.jsonl")
    recon = [r for r in recon if isinstance(r, dict) and start_ms <= int(r.get("ts_ms", 0) or 0) <= end_ms]
    last_recon_sev = str(recon[-1].get("severity", "")).upper() if recon else None

    exec_ev = _tail_jsonl(out_root / "executor_events.jsonl")
    exec_ev = [e for e in exec_ev if isinstance(e, dict) and start_ms <= int(e.get("ts_ms", 0) or 0) <= end_ms]
    by_kind: dict[str, int] = {}
    stop_confirm_failed = 0
    stop_confirm_failed_2013 = 0
    stop_recreated_ok = 0
    stop_recreated_failed = 0
    for e in exec_ev:
        kind = str(e.get("kind", "") or "")
        if kind:
            by_kind[kind] = by_kind.get(kind, 0) + 1
        if kind == "STOP_CONFIRM_FAILED":
            stop_confirm_failed += 1
            if _err_has_2013(e):
                stop_confirm_failed_2013 += 1
        if kind == "STOP_RECREATED_OK":
            stop_recreated_ok += 1
        if kind == "STOP_RECREATED_FAILED":
            stop_recreated_failed += 1

    time_skew = _time_skew_summary(exec_ev)

    alerts = _tail_jsonl(out_root / "alerts.jsonl")
    alerts = [a for a in alerts if isinstance(a, dict) and start_ms <= int(a.get("ts_ms", 0) or 0) <= end_ms]
    alerts_by_kind: dict[str, int] = {}
    for a in alerts:
        k = str(a.get("kind", "") or "")
        if k:
            alerts_by_kind[k] = alerts_by_kind.get(k, 0) + 1

    status = "PASS"
    reasons = []
    if last_recon_sev is not None and last_recon_sev not in require_recon:
        status = "FAIL"
        reasons.append(f"last_recon_severity={last_recon_sev}")
    if len(only_reduce_effective) > max_only_reduce:
        status = "FAIL"
        reasons.append(f"only_reduce_events={len(only_reduce_effective)} cap={max_only_reduce}")
    if disallow_halt and halt:
        status = "FAIL"
        reasons.append("halt_events_present")
    if int(time_skew.get("exceeded", {}).get("halt", 0) or 0) > 0:
        status = "FAIL"
        reasons.append("time_skew_halt_exceeded")

    out = {
        "ts_ms": now_ms,
        "cfg_path": cfg_path,
        "start_ms": start_ms,
        "end_ms": end_ms,
        "risk": {
            "only_reduce_events_raw": len(only_reduce_raw),
            "only_reduce_events_ignored": len(only_reduce_ignored),
            "only_reduce_events": len(only_reduce_effective),
            "halt_events": len(halt),
            "durations_ms": risk_durations_ms,
            "ignore_only_reduce_reason_substrings": ignore_only_reduce_reason_substrings,
            "ignored_only_reduce_reasons_top": sorted(ignored_reasons.items(), key=lambda x: (-x[1], x[0]))[:20],
        },
        "recon": {"last_severity": last_recon_sev},
        "executor_events": {
            "kinds_top": sorted(by_kind.items(), key=lambda x: (-x[1], x[0]))[:50],
            "stop_confirm_failed": stop_confirm_failed,
            "stop_confirm_failed_order_not_exist": stop_confirm_failed_2013,
            "stop_recreated_ok": stop_recreated_ok,
            "stop_recreated_failed": stop_recreated_failed,
        },
        "time": {"exchange_skew": time_skew},
        "alerts": {"kinds_top": sorted(alerts_by_kind.items(), key=lambda x: (-x[1], x[0]))[:50]},
        "status": status,
        "reasons": reasons,
    }
    out_root.mkdir(parents=True, exist_ok=True)
    (out_root / "soak_summary.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", default="configs/m6_acceptance.json")
    ap.add_argument("--output-dir", default="")
    args = ap.parse_args()

    cfg_path = str(args.cfg or "configs/m6_acceptance.json")
    cfg = _load_json(Path(cfg_path)) or {}
    out_root = _output_root(str(args.output_dir).strip() or None)
    out = generate_soak_summary(out_root, cfg, cfg_path)
    print(json.dumps(out, ensure_ascii=False))
    if str(out.get("status", "")).upper() != "PASS":
        raise SystemExit(f"SOAK_SUMMARY NO-GO: reasons={out.get('reasons')}")


if __name__ == "__main__":
    main()
