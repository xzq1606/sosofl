import argparse
import json
import os
import time
from pathlib import Path
import csv


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")

def _tail_jsonl(path: Path, max_lines: int = 20000) -> list[dict]:
    if not path.exists():
        return []
    out: list[dict] = []
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            start = max(0, size - 2_000_000)
            f.seek(start, 0)
            data = f.read()
    except Exception:
        return []
    try:
        text = data.decode("utf-8", errors="ignore")
    except Exception:
        return []
    for ln in text.splitlines()[-max_lines:]:
        ln = ln.strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _latest_plan_path(output_dir: str) -> Path | None:
    root = Path(output_dir)
    cands = sorted(root.glob("execution_plan_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    return cands[0] if cands else None


def _norm_symbol(sym: str) -> str:
    return "".join(ch for ch in (sym or "").upper() if ch.isalnum())


def _load_plan_symbols(plan_path: Path) -> list[str]:
    out: list[str] = []
    if not plan_path.exists():
        return out
    try:
        with plan_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if not isinstance(row, dict):
                    continue
                sym = _norm_symbol(str(row.get("Symbol", "") or "").strip())
                if sym:
                    out.append(sym)
    except Exception:
        return []
    uniq: list[str] = []
    seen: set[str] = set()
    for s in out:
        if s not in seen:
            uniq.append(s)
            seen.add(s)
    return uniq


def _load_phase_gate_cfg(path: str) -> dict:
    cfg = _load_json(Path(path)) or {}
    if not isinstance(cfg, dict):
        cfg = {}
    return cfg


def _ops_recommended_commands(scale: int, suggested_action: str) -> list[str]:
    a = str(suggested_action or "").strip().upper()
    if a == "KEEP_RUNNING":
        return []
    if a == "ONLY_REDUCE":
        return ["python -m tools.ops_pause on"]
    if a == "PAUSE_ENTRIES":
        return ["python -m tools.ops_pause on"]
    if a == "FLATTEN":
        if int(scale) <= 0:
            return []
        return [
            "python -m tools.ops_pause on",
            "python -m tools.flatten_all_positions --yes",
        ]
    return []


def _infer_scale(profile: str) -> int:
    p = str(profile or "").strip().lower()
    if p in {"rollout_dryrun", "dryrun", "0"}:
        return 0
    if p in {"rollout_100", "100"}:
        return 100
    if p in {"rollout_300", "300"}:
        return 300
    if p in {"rollout_800", "800"}:
        return 800
    if p in {"rollout_1k", "1k", "1000"}:
        return 1000
    if p in {"rollout_5k", "5k", "5000"}:
        return 5000
    if p in {"rollout_10k", "10k", "10000"}:
        return 10000
    if p in {"rollout_15k", "15k", "15000"}:
        return 15000
    if p in {"rollout_25k", "25k", "25000"}:
        return 25000
    return 0


def _next_scale(scale: int) -> int | None:
    ladder = [0, 100, 300, 800, 1000, 2000, 5000, 10000, 15000, 25000]
    for i, x in enumerate(ladder):
        if int(scale) == int(x):
            return ladder[i + 1] if i + 1 < len(ladder) else None
    for x in ladder:
        if int(scale) < int(x):
            return x
    return None


def _current_phase(scale: int) -> str:
    s = int(scale)
    if s <= 0:
        return "phase_0"
    if s < 1000:
        return "phase_1"
    return "phase_3"


def _check_m9(out_root: Path) -> tuple[bool, str]:
    p = out_root / "execute_plan_result.json"
    obj = _load_json(p)
    if not obj:
        return False, f"missing execute_plan_result.json in {out_root.as_posix()}"
    results = obj.get("results", []) if isinstance(obj.get("results", []), list) else []
    dry_run = bool(obj.get("dry_run", False))
    errors = 0
    timeout = 0
    for r in results:
        if not isinstance(r, dict):
            continue
        if r.get("error") is not None:
            errors += 1
        if bool(r.get("timeout", False)):
            timeout += 1
    if errors > 0:
        return False, f"m9_errors={errors}"
    if timeout > 0:
        return False, f"m9_timeout={timeout}"

    health = _load_json(out_root / "healthcheck.json") or {}
    pause_entries = bool(health.get("pause_entries", False))
    if pause_entries:
        return True, "PASS(pause_entries_true)"

    plan_path_s = str(obj.get("plan_path", "") or "").strip()
    if not plan_path_s:
        plan_path = _latest_plan_path(str(out_root))
        if not plan_path:
            return False, "m9_missing_plan_path"
    else:
        plan_path = Path(plan_path_s)
        if not plan_path.exists():
            plan_path = out_root / Path(plan_path_s).name
    if not plan_path.exists():
        return False, f"m9_plan_not_found:{plan_path.as_posix()}"

    if dry_run:
        return False, "m9_dry_run_true"

    plan_syms = _load_plan_symbols(plan_path)
    if not plan_syms:
        return False, "m9_empty_plan_symbols"

    run_id = str(obj.get("run_id", "") or "").strip()
    plan_hash = str(obj.get("plan_hash", "") or "").strip()
    ts_end = int(obj.get("ts_ms", 0) or 0)
    if ts_end <= 0:
        ts_end = _utc_ms()
    since_ms = ts_end - 15 * 60_000

    events = _tail_jsonl(out_root / "executor_events.jsonl")
    stop_kinds = {"STOP_CONFIRMED", "STOP_PRESENT", "STOP_DUPLICATE_FOUND"}
    stop_by_sym: set[str] = set()
    fatal_hits: list[str] = []
    for e in events:
        ts = int(e.get("ts_ms", 0) or 0)
        if ts and ts < since_ms:
            continue
        if run_id and str(e.get("run_id", "") or "").strip() != run_id:
            continue
        if plan_hash and str(e.get("plan_hash", "") or "").strip() not in {"", plan_hash}:
            continue
        kind = str(e.get("kind", "") or "").strip().upper()
        if kind in {"STOP_CONFIRM_FAILED", "STOP_RECREATED_FAILED"}:
            sym = _norm_symbol(str(e.get("symbol", "") or "").strip())
            fatal_hits.append(f"{kind}:{sym}" if sym else kind)
        if kind in stop_kinds:
            sym = _norm_symbol(str(e.get("symbol", "") or "").strip())
            if sym:
                stop_by_sym.add(sym)

    if fatal_hits:
        return False, "m9_stop_fatal:" + ",".join(sorted(set(fatal_hits))[:12])

    missing = [s for s in plan_syms if s not in stop_by_sym]
    if missing:
        head = ",".join(missing[:10])
        tail = f"...(+{len(missing)-10})" if len(missing) > 10 else ""
        return False, f"m9_missing_stop_coverage:{head}{tail}"
    return True, "PASS"


def _check_m10(out_root: Path, require_time_skew_numeric: bool = True, max_abs_skew_ms: int | None = None) -> tuple[bool, str]:
    p = out_root / "healthcheck.json"
    health = _load_json(p)
    if not health:
        return False, f"missing healthcheck.json in {out_root.as_posix()}"
    if "policy_hash" not in health:
        return False, "missing policy_hash"
    if "pause_entries" not in health:
        return False, "missing pause_entries"
    t = health.get("time", None)
    if not isinstance(t, dict):
        return False, "missing time object"
    if "exchange_skew_ms" not in t:
        return False, "missing time.exchange_skew_ms"
    if require_time_skew_numeric:
        v = t.get("exchange_skew_ms", None)
        if v is None:
            return False, "exchange_skew_ms is null"
        try:
            skew = int(float(v))
        except Exception:
            return False, "exchange_skew_ms not numeric"
        if max_abs_skew_ms is not None and abs(int(skew)) > int(max_abs_skew_ms):
            return False, f"exchange_skew_ms too large: {skew} > {int(max_abs_skew_ms)}"
    return True, "PASS"


def _check_m12(out_root: Path, cfg_path: str = "configs/m12_acceptance.json") -> tuple[bool, str, dict]:
    report = _load_json(out_root / "m5_exec_quality_report.json")
    if not report:
        return False, "missing m5_exec_quality_report.json", {}
    cfg = _load_json(Path(cfg_path)) or {}
    th = cfg.get("thresholds", {}) if isinstance(cfg.get("thresholds", {}), dict) else {}
    counts = report.get("counts", {}) if isinstance(report.get("counts", {}), dict) else {}
    rates = report.get("rates", {}) if isinstance(report.get("rates", {}), dict) else {}
    slip = report.get("adverse_slippage_bps", {}) if isinstance(report.get("adverse_slippage_bps", {}), dict) else {}
    fills = int(counts.get("fills", report.get("fills_count", 0) or 0) or 0)
    cancel_rate = float(rates.get("cancel_rate", report.get("cancel_rate", 0.0) or 0.0) or 0.0)
    mean_slip = float(slip.get("mean", report.get("slippage_bps_mean", 0.0) or 0.0) or 0.0)
    p90_slip = float(slip.get("p90", report.get("slippage_bps_p90", 0.0) or 0.0) or 0.0)
    require_fills = bool(th.get("require_fills", False))
    if require_fills and fills <= 0:
        return False, "require_fills but fills_count=0", report
    cap_cancel = float(th.get("cancel_rate_cap", 1.0) or 1.0)
    if cancel_rate > cap_cancel:
        return False, f"cancel_rate={cancel_rate} cap={cap_cancel}", report
    cap_mean = float(th.get("mean_slippage_bps_cap", 1e9) or 1e9)
    if mean_slip > cap_mean:
        return False, f"mean_slippage_bps={mean_slip} cap={cap_mean}", report
    cap_p90 = float(th.get("p90_slippage_bps_cap", 1e9) or 1e9)
    if p90_slip > cap_p90:
        return False, f"p90_slippage_bps={p90_slip} cap={cap_p90}", report
    return True, "PASS", report


def _check_snapshot_window(out_root: Path, start_ms: int, end_ms: int, min_hours_covered: float, max_gap_sec: int) -> tuple[bool, list[str], dict]:
    try:
        from tools.soak_summary import _tail_jsonl
    except Exception:
        return False, ["snapshot_reader_unavailable"], {}

    snaps = _tail_jsonl(out_root / "live_pnl_snapshot.jsonl", max_lines=200000)
    xs: list[int] = []
    for s in snaps:
        if not isinstance(s, dict):
            continue
        ts = int(s.get("ts_ms", 0) or 0)
        if start_ms <= ts <= end_ms:
            xs.append(ts)
    xs.sort()
    reasons: list[str] = []
    if len(xs) < 2:
        reasons.append("insufficient_snapshots")
        return False, reasons, {"count": len(xs)}
    covered_h = float(xs[-1] - xs[0]) / 3600_000.0
    if covered_h < float(min_hours_covered):
        reasons.append(f"insufficient_coverage_hours={covered_h:.2f} need={float(min_hours_covered):.2f}")
    max_gap_ms = 0
    for i in range(1, len(xs)):
        max_gap_ms = max(max_gap_ms, xs[i] - xs[i - 1])
    if int(max_gap_ms) > int(max_gap_sec) * 1000:
        reasons.append(f"max_gap_ms={int(max_gap_ms)} cap_ms={int(max_gap_sec)*1000}")
    return (len(reasons) == 0), reasons, {"count": len(xs), "covered_hours": covered_h, "max_gap_ms": int(max_gap_ms)}


def _recon_window_stats(out_root: Path, start_ms: int, end_ms: int) -> dict:
    try:
        from tools.soak_summary import _tail_jsonl
    except Exception:
        return {"count": 0}
    xs = _tail_jsonl(out_root / "reconciliation_report.jsonl", max_lines=200000)
    sev_counts: dict[str, int] = {}
    last = None
    for x in xs:
        if not isinstance(x, dict):
            continue
        ts = int(x.get("ts_ms", 0) or 0)
        if not (start_ms <= ts <= end_ms):
            continue
        sev = str(x.get("severity", "") or "").upper() or "UNKNOWN"
        sev_counts[sev] = sev_counts.get(sev, 0) + 1
        last = sev
    total = sum(sev_counts.values())
    return {"count": total, "last": last, "counts": dict(sorted(sev_counts.items(), key=lambda kv: (-kv[1], kv[0])))}


def _risk_window_stats(out_root: Path, start_ms: int, end_ms: int) -> dict:
    try:
        from tools.soak_summary import _tail_jsonl
    except Exception:
        return {"count": 0}
    rows = _tail_jsonl(out_root / "risk_events.jsonl", max_lines=200000)
    events = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        ts = int(r.get("ts_ms", 0) or 0)
        if not (start_ms <= ts <= end_ms):
            continue
        nm = str(r.get("new_mode", "") or "").upper() or "UNKNOWN"
        reason = str(r.get("reason", "") or "").strip() or "UNKNOWN"
        events.append({"ts_ms": ts, "new_mode": nm, "reason": reason})
    events.sort(key=lambda x: int(x.get("ts_ms", 0) or 0))
    modes: dict[str, int] = {}
    reasons: dict[str, int] = {}
    for e in events:
        modes[e["new_mode"]] = modes.get(e["new_mode"], 0) + 1
        rk = f"{e['new_mode']}|{e['reason']}"
        reasons[rk] = reasons.get(rk, 0) + 1
    last_mode = events[-1]["new_mode"] if events else None
    last_reason = events[-1]["reason"] if events else None

    durations: dict[str, int] = {}
    if events:
        prev_mode = events[0]["new_mode"]
        prev_ts = max(start_ms, int(events[0]["ts_ms"]))
        for e in events[1:]:
            ts = int(e["ts_ms"])
            if ts > prev_ts:
                durations[prev_mode] = durations.get(prev_mode, 0) + int(ts - prev_ts)
            prev_mode = e["new_mode"]
            prev_ts = ts
        if end_ms > prev_ts:
            durations[prev_mode] = durations.get(prev_mode, 0) + int(end_ms - prev_ts)

    only_reduce_events = int(modes.get("ONLY_REDUCE", 0) or 0)
    halt_events = int(modes.get("HALT", 0) or 0)
    only_reduce_duration_ms = int(durations.get("ONLY_REDUCE", 0) or 0)
    halt_duration_ms = int(durations.get("HALT", 0) or 0)

    reasons_top = dict(sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))[:20])
    modes_top = dict(sorted(modes.items(), key=lambda kv: (-kv[1], kv[0]))[:10])
    return {
        "count": len(events),
        "last_mode": last_mode,
        "last_reason": last_reason,
        "modes": modes_top,
        "reasons_top": reasons_top,
        "durations_ms": durations,
        "only_reduce_events": only_reduce_events,
        "halt_events": halt_events,
        "only_reduce_duration_ms": only_reduce_duration_ms,
        "halt_duration_ms": halt_duration_ms,
    }


def _load_phase_history(out_root: Path, window_hours: float = 96.0) -> list[dict]:
    p = out_root / "phase_gate_history.jsonl"
    if not p.exists():
        return []
    cutoff = _utc_ms() - int(float(window_hours) * 3600 * 1000)
    out: list[dict] = []
    try:
        with p.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                ts = int(obj.get("ts_ms", 0) or 0)
                if ts < cutoff:
                    continue
                out.append(obj)
    except Exception:
        return []
    out.sort(key=lambda x: int(x.get("ts_ms", 0) or 0))
    return out


def _count_spaced_go(history: list[dict], scale: int, min_spacing_hours: float = 4.0, need: int = 3) -> int:
    min_gap = int(float(min_spacing_hours) * 3600 * 1000)
    times = []
    for h in history:
        # NOTE: history records use "current_scale", not "scale"
        record_scale = h.get("current_scale", h.get("scale", -1))
        if int(record_scale if record_scale is not None else -1) != int(scale):
            continue
        v = str((h.get("core_verdict", None) if "core_verdict" in h else h.get("verdict", "")) or "").upper()
        if v != "GO":
            continue
        times.append(int(h.get("ts_ms", 0) or 0))
    times.sort()
    picked = []
    for t in times:
        if not picked or (t - picked[-1]) >= min_gap:
            picked.append(t)
        if len(picked) >= int(need):
            break
    return len(picked)


def _is_progress_blocker(b: str, scale: int) -> bool:
    s = str(b or "").strip()
    if not s:
        return False
    if s.startswith("insufficient_coverage_hours="):
        return True
    if s.startswith("need_spaced_go>="):
        return True
    if s in {"insufficient_snapshots"}:
        return True
    if s.startswith("baseline_missing_for_relative_exec_quality"):
        return True
    if scale <= 0 and s.startswith("m10:exchange_skew_ms is null"):
        return True
    if scale <= 0 and s.startswith("m10:missing time.exchange_skew_ms"):
        return True
    return False


def _suggest_action(scale: int, verdict: str, blockers: list[str], risk_recent: dict | None = None, risk_cfg: dict | None = None) -> str:
    v = str(verdict or "").upper()
    if v == "GO":
        return "NONE"
    if int(scale) <= 0:
        return "KEEP_RUNNING"
    rr = risk_recent if isinstance(risk_recent, dict) else {}
    rc = risk_cfg if isinstance(risk_cfg, dict) else {}
    if bool(rc.get("halt_any_flatten", True)) and int(rr.get("halt_events", 0) or 0) > 0:
        return "FLATTEN"
    only_reduce_events = int(rr.get("only_reduce_events", 0) or 0)
    only_reduce_dur_sec = float(rr.get("only_reduce_duration_ms", 0) or 0) / 1000.0
    pause_cap = int(rc.get("only_reduce_events_pause", 5) or 5)
    dur_cap = float(rc.get("only_reduce_duration_sec_pause", 600) or 600)
    warn_cap = int(rc.get("only_reduce_events_warn", 2) or 2)
    if only_reduce_events >= pause_cap or only_reduce_dur_sec >= dur_cap:
        return "PAUSE_ENTRIES"
    if only_reduce_events >= warn_cap:
        return "ONLY_REDUCE"
    bs = [str(b or "") for b in blockers]
    if any(("halt" in b.lower()) for b in bs):
        return "FLATTEN"
    for b in bs:
        if "last_recon_severity=WARN" in b.upper():
            return "ONLY_REDUCE"
    if any(b.lower().startswith("m10:") for b in bs):
        return "PAUSE_ENTRIES"
    if any(b.lower().startswith("m9:") for b in bs):
        return "PAUSE_ENTRIES"
    if any(b.lower().startswith("m12:") for b in bs):
        return "PAUSE_ENTRIES"
    if any("last_recon_severity=" in b.lower() for b in bs):
        return "PAUSE_ENTRIES"
    if any("max_gap_ms=" in b.lower() for b in bs):
        return "PAUSE_ENTRIES"
    return "PAUSE_ENTRIES"


def _recovery_conditions(scale: int, blockers: list[str]) -> list[str]:
    if int(scale) <= 0:
        return ["continue_running_until_phase_gate_go"]
    out: list[str] = []
    for b in blockers:
        s = str(b or "").strip()
        if not s:
            continue
        if s.startswith("insufficient_coverage_hours="):
            out.append("wait_until_coverage_meets_requirement")
        elif s.startswith("max_gap_ms=") or s == "insufficient_snapshots":
            out.append("ensure_snapshots_continuously_written_within_gap_cap")
        elif s.startswith("time_skew_"):
            out.append("ensure_time_skew_below_thresholds_for_multiple_cycles")
        elif s.startswith("m10:"):
            out.append("healthcheck_time_skew_field_numeric_and_recent")
        elif s.startswith("m9:"):
            out.append("execution_plan_result_has_no_errors_timeouts_missing_stop")
        elif s.startswith("m12:") or "slip_" in s or "fill_rate_" in s or "cancel_rate_" in s:
            out.append("exec_quality_metrics_within_caps_or_reduce_notional")
        elif s.startswith("need_age>=72h_or_fills>=100"):
            out.append("accumulate_minimum_runtime_or_fills_sample")
        else:
            out.append("resolve_blocker_and_recheck")
    uniq: list[str] = []
    for x in out:
        if x not in uniq:
            uniq.append(x)
    return uniq


def _blocker_resolution(
    blockers: list[str],
    *,
    scale: int,
    snap_metrics: dict,
    min_hours_covered: float,
    max_snapshot_gap_sec: int,
    recon_stats: dict,
    require_recon: list[str],
    exceeded: dict,
    skew_only_reduce_exceeded: int,
    max_skew_only_reduce_exceeded: int,
    m10_ok: bool,
    m10_msg: str,
    m9_ok: bool | None,
    m9_msg: str | None,
    m12_ok: bool | None,
    m12_msg: str | None,
    spaced_go: int | None,
    spaced_need: int | None,
    spaced_min_spacing_hours: float | None,
    min_age_h: float | None,
    min_fills: int | None,
    age_h: float | None,
    fills: int | None,
    baseline_present: bool | None,
) -> list[dict]:
    out: list[dict] = []
    for b in blockers:
        s = str(b or "").strip()
        if not s:
            continue
        item: dict = {"blocker": s}
        if s.startswith("insufficient_coverage_hours="):
            item["type"] = "progress"
            item["required"] = {"min_hours_covered": float(min_hours_covered)}
            item["observed"] = {"covered_hours": float(snap_metrics.get("covered_hours", 0.0) or 0.0), "snapshots_count": int(snap_metrics.get("count", 0) or 0)}
        elif s.startswith("max_gap_ms=") or s == "insufficient_snapshots":
            item["type"] = "data_continuity"
            item["required"] = {"max_snapshot_gap_sec": int(max_snapshot_gap_sec)}
            item["observed"] = {"max_gap_ms": int(snap_metrics.get("max_gap_ms", 0) or 0), "snapshots_count": int(snap_metrics.get("count", 0) or 0)}
        elif s.startswith("need_spaced_go>="):
            item["type"] = "progress"
            item["required"] = {"need_spaced_go": int(spaced_need or 0), "min_spacing_hours": spaced_min_spacing_hours}
            item["observed"] = {"spaced_go": int(spaced_go or 0)}
        elif s.startswith("m10:"):
            item["type"] = "healthcheck"
            item["required"] = {"m10_ok": True}
            item["observed"] = {"m10_ok": bool(m10_ok), "detail": str(m10_msg or "")}
        elif s.startswith("m9:"):
            item["type"] = "execution"
            item["required"] = {"m9_ok": True}
            item["observed"] = {"m9_ok": bool(m9_ok), "detail": str(m9_msg or "")}
        elif s.startswith("m12:") or "slip_" in s or "fill_rate_" in s or "cancel_rate_" in s:
            item["type"] = "execution_quality"
            item["required"] = {"m12_ok": True}
            item["observed"] = {"m12_ok": bool(m12_ok), "detail": str(m12_msg or "")}
        elif s.startswith("time_skew_halt_exceeded") or s.startswith("time_skew_only_reduce_exceeded"):
            item["type"] = "time_skew"
            item["required"] = {"halt_exceeded": 0, "max_only_reduce_exceeded": int(max_skew_only_reduce_exceeded)}
            item["observed"] = {"exceeded": dict(exceeded), "only_reduce_exceeded": int(skew_only_reduce_exceeded)}
        elif s.startswith("last_recon_severity="):
            item["type"] = "reconciliation"
            item["required"] = {"severities": list(require_recon)}
            item["observed"] = dict(recon_stats)
        elif s.startswith("need_age>=") or s.startswith("need_age>=72h_or_fills>=100"):
            item["type"] = "profitability_sample"
            item["required"] = {"min_age_hours": float(min_age_h or 0.0), "min_fills": int(min_fills or 0)}
            item["observed"] = {"age_hours": float(age_h or 0.0), "fills": int(fills or 0)}
        elif s.startswith("baseline_missing_for_relative_exec_quality"):
            item["type"] = "progress"
            item["required"] = {"baseline_present": True}
            item["observed"] = {"baseline_present": bool(baseline_present)}
        else:
            item["type"] = "unknown"
        out.append(item)
    return out


def _relative_exec_quality_ok(baseline: dict, current: dict, rules: dict) -> tuple[bool, list[str]]:
    reasons = []
    b_slip = baseline.get("adverse_slippage_bps", {}) if isinstance(baseline.get("adverse_slippage_bps", {}), dict) else {}
    c_slip = current.get("adverse_slippage_bps", {}) if isinstance(current.get("adverse_slippage_bps", {}), dict) else {}
    b_rates = baseline.get("rates", {}) if isinstance(baseline.get("rates", {}), dict) else {}
    c_rates = current.get("rates", {}) if isinstance(current.get("rates", {}), dict) else {}
    b_p50 = float(b_slip.get("p50", 0.0) or 0.0)
    b_p90 = float(b_slip.get("p90", 0.0) or 0.0)
    b_max = float(b_slip.get("max", 0.0) or 0.0)
    c_p50 = float(c_slip.get("p50", 0.0) or 0.0)
    c_p90 = float(c_slip.get("p90", 0.0) or 0.0)
    c_max = float(c_slip.get("max", 0.0) or 0.0)
    b_fill = float(b_rates.get("fill_rate", 0.0) or 0.0)
    c_fill = float(c_rates.get("fill_rate", 0.0) or 0.0)
    b_cancel = float(b_rates.get("cancel_rate", 0.0) or 0.0)
    c_cancel = float(c_rates.get("cancel_rate", 0.0) or 0.0)
    p50_ratio_cap = float(rules.get("p50_ratio_cap", 1.5) or 1.5)
    p90_ratio_cap = float(rules.get("p90_ratio_cap", 2.0) or 2.0)
    max_ratio_cap = float(rules.get("max_ratio_cap", 3.0) or 3.0)
    fill_drop_cap = float(rules.get("fill_rate_drop_cap", 0.10) or 0.10)
    cancel_ratio_cap = float(rules.get("cancel_rate_ratio_cap", 1.2) or 1.2)
    if b_p50 > 0 and (c_p50 / b_p50) > p50_ratio_cap:
        reasons.append(f"slip_p50_ratio={c_p50/b_p50:.2f} cap={p50_ratio_cap}")
    if b_p90 > 0 and (c_p90 / b_p90) > p90_ratio_cap:
        reasons.append(f"slip_p90_ratio={c_p90/b_p90:.2f} cap={p90_ratio_cap}")
    if b_max > 0 and (c_max / b_max) > max_ratio_cap:
        reasons.append(f"slip_max_ratio={c_max/b_max:.2f} cap={max_ratio_cap}")
    if b_fill > 0 and (b_fill - c_fill) > fill_drop_cap:
        reasons.append(f"fill_rate_drop={b_fill-c_fill:.2f} cap={fill_drop_cap}")
    if b_cancel > 0 and (c_cancel / b_cancel) > cancel_ratio_cap:
        reasons.append(f"cancel_rate_ratio={c_cancel/b_cancel:.2f} cap={cancel_ratio_cap}")
    return (len(reasons) == 0), reasons


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--profile", default="")
    ap.add_argument("--scale", type=int, default=None)
    ap.add_argument("--m12-cfg", default="configs/m12_acceptance.json")
    ap.add_argument("--phase-gate-cfg", default="configs/phase_gate.json")
    ap.add_argument("--record-baseline-scale", type=int, default=100)
    ap.add_argument("--baseline-path", default="")
    ap.add_argument("--strict-exit", action="store_true")
    args = ap.parse_args()

    try:
        from tools.runtime_env import get_output_dir

        output_dir = str(args.output_dir or "").strip() or get_output_dir()
    except Exception:
        output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir)

    from tools.acceptance_run_registry import append_event, get_current_run_id

    run_id = get_current_run_id()
    profile = str(args.profile or "").strip() or str(os.environ.get("ACCEPTANCE_PROFILE", "") or "").strip()
    if not profile:
        st = _load_json(out_root / "acceptance_state.json") or {}
        profile = str(st.get("profile") or "").strip()
    profile = profile or "rollout_dryrun"
    scale = int(args.scale) if args.scale is not None else _infer_scale(profile)
    phase = _current_phase(scale)
    next_scale = _next_scale(scale)

    phase_gate_cfg = _load_phase_gate_cfg(str(args.phase_gate_cfg or "configs/phase_gate.json").strip() or "configs/phase_gate.json")
    progress_blockers_cfg = phase_gate_cfg.get("progress_blockers", {}) if isinstance(phase_gate_cfg.get("progress_blockers", {}), dict) else {}
    time_skew_caps = phase_gate_cfg.get("time_skew_caps", {}) if isinstance(phase_gate_cfg.get("time_skew_caps", {}), dict) else {}
    rel_rules_cfg = phase_gate_cfg.get("relative_exec_quality_rules", {}) if isinstance(phase_gate_cfg.get("relative_exec_quality_rules", {}), dict) else {}
    profit_min_cfg = phase_gate_cfg.get("profitability_sample_min", {}) if isinstance(phase_gate_cfg.get("profitability_sample_min", {}), dict) else {}
    risk_window_cfg = phase_gate_cfg.get("risk_window", {}) if isinstance(phase_gate_cfg.get("risk_window", {}), dict) else {}

    cfg_path = "configs/m6_acceptance_24h.json" if scale <= 0 else ("configs/m6_acceptance_6h.json" if scale < 1000 else "configs/m6_acceptance_24h.json")
    if scale in {300, 800}:
        cfg_path = "configs/m6_acceptance_2h.json"

    from tools.soak_summary import generate_soak_summary

    cfg = _load_json(Path(cfg_path)) or {}
    soak = generate_soak_summary(out_root, cfg, cfg_path)

    verdict = "GO"
    can_upgrade = True
    reasons: list[str] = []
    blockers: list[str] = []

    soak_status = str(soak.get("status", "") or "").upper()
    if soak_status != "PASS":
        verdict = "NO_GO"
        can_upgrade = False
        blockers += [str(x) for x in (soak.get("reasons", []) or []) if str(x).strip()]

    min_hours_covered = float(cfg.get("min_hours_covered", 0) or 0.0)
    max_snapshot_gap_sec = int(cfg.get("max_snapshot_gap_sec", 180) or 180)
    start_ms = int(soak.get("start_ms", 0) or 0)
    end_ms = int(soak.get("end_ms", 0) or 0)
    snap_ok, snap_reasons, snap_metrics = _check_snapshot_window(
        out_root,
        start_ms=start_ms,
        end_ms=end_ms,
        min_hours_covered=min_hours_covered,
        max_gap_sec=max_snapshot_gap_sec,
    )
    if not snap_ok:
        verdict = "NO_GO"
        can_upgrade = False
        blockers += snap_reasons

    recon_stats = _recon_window_stats(out_root, start_ms=start_ms, end_ms=end_ms)

    now_ms = _utc_ms()
    lookback_min = float(risk_window_cfg.get("lookback_minutes", 15) or 15)
    risk_recent = _risk_window_stats(out_root, start_ms=now_ms - int(lookback_min * 60_000), end_ms=now_ms)

    time_skew = ((soak.get("time", {}) or {}).get("exchange_skew", {}) or {})
    exceeded = time_skew.get("exceeded", {}) if isinstance(time_skew.get("exceeded", {}), dict) else {}
    skew_only_reduce_exceeded = int(exceeded.get("only_reduce", 0) or 0)
    skew_halt_exceeded = int(exceeded.get("halt", 0) or 0)
    max_skew_only_reduce_exceeded = int(
        (time_skew_caps.get("scale_0_max_only_reduce_exceeded", 1) if scale <= 0 else time_skew_caps.get("scale_gt0_max_only_reduce_exceeded", 2)) or 0
    )
    if skew_halt_exceeded > 0:
        verdict = "NO_GO"
        can_upgrade = False
        blockers.append("time_skew_halt_exceeded")
    if skew_only_reduce_exceeded > max_skew_only_reduce_exceeded:
        verdict = "NO_GO"
        can_upgrade = False
        blockers.append(f"time_skew_only_reduce_exceeded={skew_only_reduce_exceeded} cap={max_skew_only_reduce_exceeded}")

    m10_ok, m10_msg = _check_m10(out_root, require_time_skew_numeric=(scale > 0), max_abs_skew_ms=None)
    if not m10_ok:
        verdict = "NO_GO"
        can_upgrade = False
        blockers.append(f"m10:{m10_msg}")

    m9_ok = None
    m9_msg = None
    m12_ok = None
    m12_msg = None
    exec_report = {}
    baseline_present = None
    if scale > 0:
        m9_ok, m9_msg = _check_m9(out_root)
        if not m9_ok:
            verdict = "NO_GO"
            can_upgrade = False
            blockers.append(f"m9:{m9_msg}")

        m12_ok, m12_msg, exec_report = _check_m12(out_root, cfg_path=str(args.m12_cfg))
        if not m12_ok:
            verdict = "NO_GO"
            can_upgrade = False
            blockers.append(f"m12:{m12_msg}")
        else:
            reasons.append("m12_exec_quality_pass")

        baseline_path = str(args.baseline_path or "").strip()
        if not baseline_path:
            baseline_path = str(out_root / "phase_baseline_exec_quality.json")
        baseline = _load_json(Path(baseline_path)) or {}
        baseline_present = bool(baseline.get("m5_exec_quality_report", {})) if isinstance(baseline, dict) else False
        if scale == int(args.record_baseline_scale) and m12_ok:
            baseline_out = {
                "ts_ms": _utc_ms(),
                "profile": profile,
                "scale": scale,
                "m5_exec_quality_report": exec_report,
            }
            _write_json(Path(baseline_path), baseline_out)
            reasons.append(f"baseline_recorded_scale={scale}")

        rel_applies = rel_rules_cfg.get("applies_to_scales", [300, 800])
        if not isinstance(rel_applies, list):
            rel_applies = [300, 800]
        if int(scale) in {int(x) for x in rel_applies if str(x).strip()}:
            base_rep = baseline.get("m5_exec_quality_report", {}) if isinstance(baseline.get("m5_exec_quality_report", {}), dict) else {}
            if not base_rep:
                verdict = "OBSERVE" if verdict == "GO" else verdict
                can_upgrade = False
                blockers.append("baseline_missing_for_relative_exec_quality")
            else:
                ok, rel_reasons = _relative_exec_quality_ok(
                    base_rep,
                    exec_report,
                    {
                        "p50_ratio_cap": float(rel_rules_cfg.get("p50_ratio_cap", 1.5) or 1.5),
                        "p90_ratio_cap": float(rel_rules_cfg.get("p90_ratio_cap", 2.0) or 2.0),
                        "max_ratio_cap": float(rel_rules_cfg.get("max_ratio_cap", 3.0) or 3.0),
                        "fill_rate_drop_cap": float(rel_rules_cfg.get("fill_rate_drop_cap", 0.10) or 0.10),
                        "cancel_rate_ratio_cap": float(rel_rules_cfg.get("cancel_rate_ratio_cap", 1.2) or 1.2),
                    },
                )
                if not ok:
                    verdict = "NO_GO"
                    can_upgrade = False
                    blockers += rel_reasons
                else:
                    reasons.append("relative_exec_quality_ok")

    # IMPORTANT: core_verdict must be captured BEFORE spaced_go check
    # so that _count_spaced_go can find "GO" records in history
    core_verdict_before_spaced = str(verdict)
    core_can_upgrade_before_spaced = bool(can_upgrade and str(verdict).upper() == "GO")

    if scale <= 0:
        history = _load_phase_history(out_root, window_hours=96.0)
        spaced_cfg = progress_blockers_cfg.get("require_spaced_go", {}) if isinstance(progress_blockers_cfg.get("require_spaced_go", {}), dict) else {}
        need = int(spaced_cfg.get("need", 3) or 3)
        min_spacing_hours = float(spaced_cfg.get("min_spacing_hours", 4.0) or 4.0)
        spaced_go = _count_spaced_go(history, scale=0, min_spacing_hours=min_spacing_hours, need=need)
        if spaced_go < need:
            verdict = "OBSERVE" if verdict == "GO" else verdict
            can_upgrade = False
            blockers.append(f"need_spaced_go>={need} got={spaced_go}")
        else:
            reasons.append("spaced_go>=3")
    else:
        spaced_go = None
        need = None
        min_spacing_hours = None

    if scale >= 1000:
        meta = _load_json(out_root / "acceptance_runs" / run_id / "acceptance_run.json") or {}
        ts_start = int(meta.get("ts_ms_start", 0) or 0)
        age_h = (max(0, _utc_ms() - ts_start) / 3600_000.0) if ts_start > 0 else 0.0
        fills = 0
        rep = _load_json(out_root / "m5_exec_quality_report.json") or {}
        if isinstance(rep.get("counts", {}), dict):
            fills = int((rep.get("counts", {}) or {}).get("fills", 0) or 0)
        min_age_h = float(profit_min_cfg.get("min_age_hours", 72.0) or 72.0)
        min_fills = int(profit_min_cfg.get("min_fills", 100) or 100)
        if age_h < min_age_h and fills < min_fills:
            verdict = "OBSERVE" if verdict == "GO" else verdict
            can_upgrade = False
            blockers.append(f"need_age>={min_age_h:.0f}h_or_fills>={min_fills} age_h={age_h:.1f} fills={fills}")
        else:
            reasons.append("profitability_sample_min_met")
    else:
        min_age_h = None
        min_fills = None
        age_h = None
        fills = None

    require_recon = list(cfg.get("require_recon_severity", ["OK"]) or ["OK"])

    # Use core_verdict captured BEFORE spaced_go check for history recording
    # This allows spaced_go to accumulate even when spaced_go < 3
    core_verdict = core_verdict_before_spaced if scale <= 0 else str(verdict)
    core_can_upgrade = core_can_upgrade_before_spaced if scale <= 0 else bool(can_upgrade and str(verdict).upper() == "GO")

    suggested_action = _suggest_action(scale, verdict, blockers, risk_recent=risk_recent, risk_cfg=risk_window_cfg)
    payload = {
        "ts_ms": _utc_ms(),
        "run_id": run_id,
        "profile": profile,
        "phase_gate_cfg": str(args.phase_gate_cfg),
        "current_phase": phase,
        "current_scale": scale,
        "core_verdict": core_verdict,
        "core_can_upgrade": core_can_upgrade,
        "verdict": verdict,
        "can_upgrade": bool(can_upgrade and verdict == "GO"),
        "next_scale": next_scale,
        "reasons": reasons,
        "blockers": blockers,
        "suggested_action": suggested_action,
        "recovery_conditions": _recovery_conditions(scale, blockers),
        "recommended_commands": _ops_recommended_commands(scale, suggested_action),
        "recovery_checks": {
            "snapshots": {"ok": bool(snap_ok), "required": {"min_hours_covered": min_hours_covered, "max_snapshot_gap_sec": max_snapshot_gap_sec}, "observed": snap_metrics},
            "reconciliation": {"required": require_recon, "observed": recon_stats},
            "time_skew": {"caps": {"max_only_reduce_exceeded": max_skew_only_reduce_exceeded}, "observed": {"exceeded": exceeded}},
            "risk_window": {"required": risk_window_cfg, "observed": risk_recent},
            "m10_healthcheck": {"ok": bool(m10_ok), "detail": m10_msg},
            "m9_execution": {"ok": None if m9_ok is None else bool(m9_ok), "detail": m9_msg},
            "m12_exec_quality": {"ok": None if m12_ok is None else bool(m12_ok), "detail": m12_msg},
            "spaced_go": {"required": None if need is None else {"need": int(need), "min_spacing_hours": min_spacing_hours}, "observed": None if spaced_go is None else {"spaced_go": int(spaced_go)}},
        },
        "evidence": {
            "soak_cfg": cfg_path,
            "soak_status": soak_status,
            "soak_reasons": soak.get("reasons", []),
            "snapshots": snap_metrics,
            "required": {"min_hours_covered": min_hours_covered, "max_snapshot_gap_sec": max_snapshot_gap_sec},
            "only_reduce_events": int(((soak.get("risk", {}) or {}).get("only_reduce_events", 0) or 0)),
            "halt_events": int(((soak.get("risk", {}) or {}).get("halt_events", 0) or 0)),
            "last_recon": ((soak.get("recon", {}) or {}).get("last_severity", None)),
            "time_skew_exceeded": exceeded,
        },
    }
    payload["blocker_resolution"] = _blocker_resolution(
        blockers,
        scale=scale,
        snap_metrics=snap_metrics,
        min_hours_covered=min_hours_covered,
        max_snapshot_gap_sec=max_snapshot_gap_sec,
        recon_stats=recon_stats,
        require_recon=require_recon,
        exceeded=exceeded,
        skew_only_reduce_exceeded=skew_only_reduce_exceeded,
        max_skew_only_reduce_exceeded=max_skew_only_reduce_exceeded,
        m10_ok=m10_ok,
        m10_msg=m10_msg,
        m9_ok=m9_ok,
        m9_msg=m9_msg,
        m12_ok=m12_ok,
        m12_msg=m12_msg,
        spaced_go=spaced_go,
        spaced_need=need,
        spaced_min_spacing_hours=min_spacing_hours,
        min_age_h=min_age_h,
        min_fills=min_fills,
        age_h=age_h,
        fills=fills,
        baseline_present=baseline_present,
    )

    if verdict == "NO_GO" and blockers and all(_is_progress_blocker(b, scale) for b in blockers):
        payload["verdict"] = "OBSERVE"
        payload["can_upgrade"] = False
        payload["suggested_action"] = _suggest_action(scale, payload["verdict"], blockers, risk_recent=risk_recent, risk_cfg=risk_window_cfg)
        payload["recommended_commands"] = _ops_recommended_commands(scale, payload["suggested_action"])

    _write_json(out_root / "phase_gate_latest.json", payload)
    _append_jsonl(out_root / "phase_gate_history.jsonl", payload)

    run_dir = out_root / "acceptance_runs" / run_id / "phase_gate"
    stem = time.strftime("%Y%m%d_%H%M%S", time.gmtime(payload["ts_ms"] / 1000))
    _write_json(run_dir / f"phase_gate_{stem}.json", payload)
    _write_json(run_dir / "phase_gate_latest.json", payload)

    append_event(
        "phase_gate_verdict",
        status=str(payload.get("verdict", verdict)),
        profile=profile,
        scale=scale,
        can_upgrade=bool(payload.get("can_upgrade", False)),
        next_scale=next_scale,
        reasons=reasons,
        blockers=blockers,
        phase=phase,
        artifact=str((run_dir / "phase_gate_latest.json").as_posix()),
    )

    print(json.dumps(payload, ensure_ascii=False))
    if verdict == "NO_GO" and bool(args.strict_exit):
        raise SystemExit(f"PHASE_GATE NO-GO: blockers={blockers}")


if __name__ == "__main__":
    main()
