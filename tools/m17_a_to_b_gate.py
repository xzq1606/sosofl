from __future__ import annotations

import argparse
import csv
import json
import os
import math
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _to_int(x, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return int(default)


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _phi(x: float) -> float:
    return 0.5 * (1.0 + math.erf(float(x) / math.sqrt(2.0)))


def _read_live_pnl_daily(path: Path, max_rows: int = 800) -> dict:
    out = {"path": path.as_posix(), "present": path.exists(), "rows": 0, "days": []}
    if not path.exists():
        return out
    days: list[dict] = []
    try:
        with path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            for r in reader:
                if not isinstance(r, dict):
                    continue
                ds = str(r.get("date", "") or "").strip()
                ni = _to_float(r.get("net_income", 0.0), 0.0)
                if ds:
                    days.append({"date": ds, "net_income": float(ni)})
    except Exception:
        return out
    days = [d for d in days if isinstance(d, dict) and d.get("date")]
    days.sort(key=lambda x: str(x.get("date", "")))
    if len(days) > int(max_rows):
        days = days[-int(max_rows) :]
    out["rows"] = int(len(days))
    out["days"] = days
    return out


def _net_income_stats(days: list[dict], *, annual_days: float = 365.0) -> dict:
    xs = [float(d.get("net_income", 0.0) or 0.0) for d in days if isinstance(d, dict)]
    n = int(len(xs))
    if n <= 1:
        return {"n": n, "pbo_proxy": None}
    mu = sum(xs) / float(n)
    var = sum((x - mu) ** 2 for x in xs) / float(max(1, n - 1))
    sd = math.sqrt(var)
    sharpe_ann = 0.0
    t_stat = 0.0
    dsr_prob = None
    if sd > 1e-12:
        sharpe_ann = float(mu / sd) * float(math.sqrt(float(annual_days)))
        t_stat = float(mu / sd) * float(math.sqrt(float(n)))
        dsr_prob = float(_phi(t_stat))
    return {
        "n": n,
        "mean": float(mu),
        "stdev": float(sd),
        "t_stat_mean_gt_0": float(t_stat),
        "sharpe_ann_proxy": float(sharpe_ann),
        "dsr_prob_sr_gt_0_proxy": dsr_prob,
        "pbo_proxy": None,
    }


def _tail_jsonl(path: Path, max_lines: int = 200000) -> list:
    try:
        from tools.soak_summary import _tail_jsonl as _tail

        return _tail(path, max_lines=max_lines)
    except Exception:
        return []


def _utc_day_window_ms(date_yyyymmdd: str) -> tuple[int, int]:
    d = datetime.strptime(date_yyyymmdd, "%Y%m%d").replace(tzinfo=timezone.utc)
    start = int(d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    end = int((d + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    return start, end


def _pick_latest_daily_date(daily_reports: Path) -> str | None:
    dates: list[str] = []
    for p in daily_reports.glob("daily_summary_*.json"):
        s = p.stem
        if not s.startswith("daily_summary_"):
            continue
        d = s.replace("daily_summary_", "")
        if len(d) == 8 and d.isdigit():
            dates.append(d)
    return max(dates) if dates else None


def _alert_is_critical(a: dict) -> bool:
    sev = str(a.get("severity", "") or "").strip().upper()
    if sev in {"CRITICAL", "P0"}:
        kind0 = str(a.get("kind", "") or "").strip().lower()
        if kind0 == "phase_e_daily_gate":
            return False
        return True
    status = str(a.get("status", "") or "").upper()
    note = str(a.get("note", "") or "").upper()
    kind = str(a.get("kind", "") or "").lower()
    if kind == "phase_e_daily_gate" and (status in {"FAIL", "ERROR"} or note.startswith(("FAIL", "ERROR"))):
        return False
    if "watchdog_killed" in kind or "fail_fast" in kind or "system_error" in kind:
        return True
    return False


def _check_stability(daily_reports: Path, latest_date: str, cfg: dict) -> tuple[bool, dict, list[str], list[str]]:
    st = cfg.get("stability", {}) if isinstance(cfg.get("stability", {}), dict) else {}
    need = _to_int(st.get("required_consecutive_days", 3), 3)
    field = str(st.get("field", "gate_ok") or "gate_ok").strip() or "gate_ok"
    require_calendar = bool(st.get("require_calendar_consecutive", True))

    try:
        d0 = datetime.strptime(latest_date, "%Y%m%d")
    except Exception:
        return False, {"latest_date": latest_date, "need": need, "field": field}, ["invalid_latest_date"], []

    checks = []
    missing = []
    bad = []
    dates = []
    for i in range(max(0, need)):
        di = d0 - timedelta(days=i)
        ds = di.strftime("%Y%m%d")
        dates.append(ds)
        p = daily_reports / f"daily_summary_{ds}.json"
        if not p.exists():
            missing.append(ds)
            checks.append({"date": ds, "present": False, "ok": False, "file": p.as_posix()})
            continue
        obj = _read_json(p)
        ok = bool(obj.get(field, False))
        if not ok:
            bad.append(ds)
        checks.append({"date": ds, "present": True, "ok": ok, "file": p.as_posix()})

    checks_sorted = sorted(checks, key=lambda x: str(x.get("date", "")))
    ok = (len(missing) == 0 and len(bad) == 0)
    if not require_calendar:
        present_ok = [x for x in checks if bool(x.get("present", False))]
        ok = (len(present_ok) >= need) and all(bool(x.get("ok", False)) for x in present_ok[:need])

    reasons: list[str] = []
    if missing:
        reasons.append("missing_daily_summary=" + ",".join(sorted(missing)))
    if bad:
        reasons.append("gate_not_ok_dates=" + ",".join(sorted(bad)))
    detail = {
        "required_consecutive_days": need,
        "field": field,
        "require_calendar_consecutive": require_calendar,
        "latest_date": latest_date,
        "checks": checks_sorted,
    }
    return ok, detail, reasons, dates


def _count_alerts(alerts_path: Path, start_ms: int, end_ms: int) -> dict:
    rows = _tail_jsonl(alerts_path, max_lines=200000)
    critical = 0
    total = 0
    last_critical_ts = None
    last_critical = None
    for a in rows:
        if not isinstance(a, dict):
            continue
        ts = _to_int(a.get("ts_ms", 0), 0)
        if not (start_ms <= ts < end_ms):
            continue
        total += 1
        if _alert_is_critical(a):
            critical += 1
            if (last_critical_ts is None) or (ts >= int(last_critical_ts)):
                last_critical_ts = int(ts)
                last_critical = {
                    "ts_ms": int(ts),
                    "kind": str(a.get("kind", "") or "")[:64],
                    "status": str(a.get("status", "") or "")[:32],
                    "note": str(a.get("note", "") or "")[:120],
                    "severity": str(a.get("severity", "") or "")[:16],
                }
    return {
        "path": alerts_path.as_posix(),
        "present": alerts_path.exists(),
        "total": int(total),
        "critical": int(critical),
        "last_critical_ts_ms": last_critical_ts,
        "last_critical": last_critical,
    }


def _count_risk_modes(
    risk_path: Path,
    start_ms: int,
    end_ms: int,
    *,
    ignore_only_reduce_reason_prefixes: list[str] | None = None,
    ignore_only_reduce_reason_substrings: list[str] | None = None,
) -> dict:
    rows = _tail_jsonl(risk_path, max_lines=200000)
    only_reduce = 0
    only_reduce_raw = 0
    only_reduce_ignored = 0
    halt = 0
    total = 0
    last = None
    ignored_by_reason: dict[str, int] = {}
    prefixes = ignore_only_reduce_reason_prefixes if isinstance(ignore_only_reduce_reason_prefixes, list) else ["ops_pause"]
    substrings = ignore_only_reduce_reason_substrings if isinstance(ignore_only_reduce_reason_substrings, list) else ["FORCED"]
    for r in rows:
        if not isinstance(r, dict):
            continue
        ts = _to_int(r.get("ts_ms", 0), 0)
        if not (start_ms <= ts < end_ms):
            continue
        total += 1
        nm = str(r.get("new_mode", "") or "").upper()
        reason = str(r.get("reason", "") or "")
        if nm == "ONLY_REDUCE":
            only_reduce_raw += 1
            rr = reason.strip()
            rr_up = rr.upper()
            is_ignored = False
            for pfx in prefixes:
                p = str(pfx or "").strip()
                if p and rr.lower().startswith(p.lower()):
                    is_ignored = True
                    break
            if not is_ignored:
                for sub in substrings:
                    s = str(sub or "").strip()
                    if s and (s.upper() in rr_up):
                        is_ignored = True
                        break
            if is_ignored:
                only_reduce_ignored += 1
                k = rr[:80] if rr else "(empty)"
                ignored_by_reason[k] = int(ignored_by_reason.get(k, 0) or 0) + 1
            else:
                only_reduce += 1
        if nm == "HALT":
            halt += 1
        if (last is None) or (ts >= int(last.get("ts_ms", 0) or 0)):
            last = {"ts_ms": int(ts), "new_mode": nm, "reason": reason[:200]}
    top = sorted([{"reason": k, "count": int(v)} for k, v in ignored_by_reason.items()], key=lambda x: int(x.get("count", 0)), reverse=True)[:6]
    return {
        "path": risk_path.as_posix(),
        "present": risk_path.exists(),
        "total": int(total),
        "only_reduce_transitions": int(only_reduce),
        "only_reduce_transitions_raw": int(only_reduce_raw),
        "only_reduce_transitions_ignored": int(only_reduce_ignored),
        "only_reduce_ignored_reasons_top": top,
        "halt_transitions": int(halt),
        "last": last,
    }


def _executor_events_non_empty(exec_path: Path) -> dict:
    rows = _tail_jsonl(exec_path, max_lines=3)
    return {"path": exec_path.as_posix(), "present": exec_path.exists(), "non_empty": bool(rows)}

def _executor_events_window_stats(exec_path: Path, start_ms: int, end_ms: int) -> dict:
    rows = _tail_jsonl(exec_path, max_lines=200000)
    xs: list[int] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        ts = _to_int(r.get("ts_ms", 0), 0)
        if start_ms <= ts < end_ms:
            xs.append(ts)
    xs.sort()
    if not xs:
        return {"path": exec_path.as_posix(), "present": exec_path.exists(), "count": 0}
    return {
        "path": exec_path.as_posix(),
        "present": exec_path.exists(),
        "count": int(len(xs)),
        "first_ts_ms": int(xs[0]),
        "last_ts_ms": int(xs[-1]),
        "span_minutes": float(xs[-1] - xs[0]) / 60_000.0,
        "age_minutes": float(end_ms - xs[-1]) / 60_000.0,
    }


def _check_latest_gate_ok(daily_reports: Path, date: str, field: str = "gate_ok") -> tuple[bool, dict, list[str]]:
    p = daily_reports / f"daily_summary_{date}.json"
    if not p.exists():
        return False, {"date": date, "file": p.as_posix(), "present": False}, [f"missing_daily_summary={date}"]
    obj = _read_json(p)
    ok = bool(obj.get(field, False))
    return ok, {"date": date, "file": p.as_posix(), "present": True, "field": field, "value": obj.get(field)}, ([] if ok else [f"latest_{field}_false"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="")
    ap.add_argument("--date", default="")
    args = ap.parse_args()

    output_dir = Path(str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip()).resolve()
    if str(args.cfg or "").strip():
        cfg_path = Path(str(args.cfg)).resolve()
    else:
        cfg_env = str(os.environ.get("M17_CFG", "") or "").strip() or str(os.environ.get("A_TO_B_GATE_CFG", "") or "").strip()
        cfg_path = Path(cfg_env).resolve() if cfg_env else (Path(__file__).resolve().parents[1] / "configs" / "m17_a_to_b_acceptance.json")
    cfg = _read_json(cfg_path) if cfg_path.exists() else {}

    daily_reports = output_dir / "daily_reports"
    date = str(args.date or "").strip() or _pick_latest_daily_date(daily_reports) or datetime.utcnow().strftime("%Y%m%d")

    alerts_path = output_dir / "alerts.jsonl"
    risk_path = output_dir / "risk_events.jsonl"
    exec_path = output_dir / "executor_events.jsonl"
    window_mode = str(cfg.get("window_mode", "daily") or "daily").strip().lower()
    if window_mode not in {"daily", "rolling"}:
        window_mode = "daily"

    ex_cfg = cfg.get("executor_events", {}) if isinstance(cfg.get("executor_events", {}), dict) else {}
    require_non_empty = bool(ex_cfg.get("require_non_empty", True))
    stats_cfg = cfg.get("statistics", {}) if isinstance(cfg.get("statistics", {}), dict) else {}
    stats_enabled = bool(stats_cfg.get("enabled", False))

    alerts_reasons: list[str] = []
    risk_reasons: list[str] = []
    exec_reasons: list[str] = []
    stats_reasons: list[str] = []

    if window_mode == "daily":
        st_ok, st_detail, st_reasons, st_dates = _check_stability(daily_reports=daily_reports, latest_date=date, cfg=cfg)
        alerts_cfg = cfg.get("alerts", {}) if isinstance(cfg.get("alerts", {}), dict) else {}
        crit_cap = _to_int(alerts_cfg.get("critical_alerts_cap", 0), 0)
        risk_cfg = cfg.get("risk_events", {}) if isinstance(cfg.get("risk_events", {}), dict) else {}
        cap_halt = _to_int(risk_cfg.get("halt_transitions_cap_per_day", 0), 0)
        cap_or = _to_int(risk_cfg.get("only_reduce_transitions_cap_per_day", 2), 2)
        ignore_pfx = risk_cfg.get("ignore_only_reduce_reason_prefixes", ["ops_pause"])
        ignore_sub = risk_cfg.get("ignore_only_reduce_reason_substrings", ["FORCED"])

        per_day = []
        alerts_ok = True
        risk_ok = True
        for ds in st_dates:
            start_ms, end_ms = _utc_day_window_ms(ds)
            a = _count_alerts(alerts_path, start_ms=start_ms, end_ms=end_ms)
            r = _count_risk_modes(
                risk_path,
                start_ms=start_ms,
                end_ms=end_ms,
                ignore_only_reduce_reason_prefixes=(ignore_pfx if isinstance(ignore_pfx, list) else ["ops_pause"]),
                ignore_only_reduce_reason_substrings=(ignore_sub if isinstance(ignore_sub, list) else ["FORCED"]),
            )
            per_day.append({"date": ds, "alerts": a, "risk": r, "window": {"start_ms": start_ms, "end_ms": end_ms}})
            if int(a.get("critical", 0) or 0) > int(crit_cap):
                alerts_ok = False
                alerts_reasons.append(f"critical_alerts[{ds}]={int(a.get('critical', 0) or 0)} cap={int(crit_cap)}")
            if int(r.get("halt_transitions", 0) or 0) > int(cap_halt):
                risk_ok = False
                risk_reasons.append(f"halt_transitions[{ds}]={int(r.get('halt_transitions', 0) or 0)} cap={int(cap_halt)}")
            if int(r.get("only_reduce_transitions", 0) or 0) > int(cap_or):
                risk_ok = False
                risk_reasons.append(f"only_reduce_transitions[{ds}]={int(r.get('only_reduce_transitions', 0) or 0)} cap={int(cap_or)}")

        exec_stat = _executor_events_non_empty(exec_path)
        exec_ok = (not require_non_empty) or bool(exec_stat.get("non_empty", False))
        if not exec_ok:
            exec_reasons.append("executor_events_empty")

        ok = bool(st_ok and alerts_ok and risk_ok and exec_ok)
        reasons = [*st_reasons, *alerts_reasons, *risk_reasons, *exec_reasons]
        checks = {
            "stability": st_detail,
            "alerts": {"critical_alerts_cap": int(crit_cap), "per_day": per_day},
            "risk_events": {"halt_transitions_cap_per_day": int(cap_halt), "only_reduce_transitions_cap_per_day": int(cap_or), "per_day": per_day},
            "executor_events": {"require_non_empty": bool(require_non_empty), "stat": exec_stat},
        }
    else:
        now_ms = int(time.time() * 1000)
        window_hours = float(cfg.get("window_hours", 48) or 48)
        start_ms = now_ms - int(max(0.0, window_hours) * 3600 * 1000)
        end_ms = now_ms
        max_critical = _to_int(cfg.get("max_critical", 0), 0)
        max_halt = _to_int(cfg.get("max_halt", 0), 0)
        max_only_reduce = _to_int(cfg.get("max_only_reduce", 4), 4)
        require_latest_gate_ok = bool(cfg.get("require_latest_gate_ok", True))
        ignore_pfx = cfg.get("ignore_only_reduce_reason_prefixes", ["ops_pause"])
        ignore_sub = cfg.get("ignore_only_reduce_reason_substrings", ["FORCED"])

        latest_ok = True
        latest_detail = {"required": bool(require_latest_gate_ok), "skipped": True}
        latest_reasons: list[str] = []
        if require_latest_gate_ok:
            latest_ok, latest_detail, latest_reasons = _check_latest_gate_ok(daily_reports=daily_reports, date=date, field="gate_ok")

        a = _count_alerts(alerts_path, start_ms=start_ms, end_ms=end_ms)
        r = _count_risk_modes(
            risk_path,
            start_ms=start_ms,
            end_ms=end_ms,
            ignore_only_reduce_reason_prefixes=(ignore_pfx if isinstance(ignore_pfx, list) else ["ops_pause"]),
            ignore_only_reduce_reason_substrings=(ignore_sub if isinstance(ignore_sub, list) else ["FORCED"]),
        )
        alerts_ok = int(a.get("critical", 0) or 0) <= int(max_critical)
        risk_ok = bool(int(r.get("halt_transitions", 0) or 0) <= int(max_halt) and int(r.get("only_reduce_transitions", 0) or 0) <= int(max_only_reduce))
        if not alerts_ok:
            alerts_reasons.append(f"critical_alerts={int(a.get('critical', 0) or 0)} cap={int(max_critical)}")
        if int(r.get("halt_transitions", 0) or 0) > int(max_halt):
            risk_reasons.append(f"halt_transitions={int(r.get('halt_transitions', 0) or 0)} cap={int(max_halt)}")
        if int(r.get("only_reduce_transitions", 0) or 0) > int(max_only_reduce):
            risk_reasons.append(f"only_reduce_transitions={int(r.get('only_reduce_transitions', 0) or 0)} cap={int(max_only_reduce)}")

        exec_stat = _executor_events_window_stats(exec_path, start_ms=start_ms, end_ms=end_ms)
        exec_ok = True
        if require_non_empty and int(exec_stat.get("count", 0) or 0) <= 0:
            exec_ok = False
            exec_reasons.append("executor_events_empty")
        min_events = _to_int(ex_cfg.get("min_events_in_window", 2), 2)
        min_span_minutes = float(ex_cfg.get("min_span_minutes", 30) or 30)
        require_recent_minutes = float(ex_cfg.get("require_recent_minutes", 30) or 30)
        if int(exec_stat.get("count", 0) or 0) < int(min_events):
            exec_ok = False
            exec_reasons.append(f"executor_events_count={int(exec_stat.get('count', 0) or 0)} need={int(min_events)}")
        if float(exec_stat.get("span_minutes", 0.0) or 0.0) < float(min_span_minutes):
            exec_ok = False
            exec_reasons.append(f"executor_events_span_minutes={float(exec_stat.get('span_minutes', 0.0) or 0.0):.2f} need={float(min_span_minutes):.2f}")
        if float(exec_stat.get("age_minutes", 1e9) or 1e9) > float(require_recent_minutes):
            exec_ok = False
            exec_reasons.append(f"executor_events_not_recent age_minutes={float(exec_stat.get('age_minutes', 0.0) or 0.0):.2f} cap={float(require_recent_minutes):.2f}")

        ok = bool(latest_ok and alerts_ok and risk_ok and exec_ok)
        reasons = [*latest_reasons, *alerts_reasons, *risk_reasons, *exec_reasons]
        checks = {
            "latest_gate_ok": latest_detail,
            "window": {"mode": "rolling", "window_hours": float(window_hours), "start_ms": int(start_ms), "end_ms": int(end_ms)},
            "alerts": {"max_critical": int(max_critical), "stats": a},
            "risk_events": {"max_halt": int(max_halt), "max_only_reduce": int(max_only_reduce), "stats": r},
            "executor_events": {
                "require_non_empty": bool(require_non_empty),
                "min_events_in_window": int(min_events),
                "min_span_minutes": float(min_span_minutes),
                "require_recent_minutes": float(require_recent_minutes),
                "stats": exec_stat,
            },
        }

    stats_check = {"enabled": bool(stats_enabled), "present": False}
    if stats_enabled:
        daily_csv = output_dir / "live_pnl_daily.csv"
        daily = _read_live_pnl_daily(daily_csv)
        stats_check["present"] = bool(daily.get("present", False))
        days_all = daily.get("days", []) if isinstance(daily.get("days", []), list) else []
        lookback_days = _to_int(stats_cfg.get("lookback_days", 0), 0)
        if lookback_days <= 0:
            lookback_days = max(2, int(float(cfg.get("window_hours", 48) or 48) / 24.0) + 1) if window_mode == "rolling" else max(2, len(st_dates) if "st_dates" in locals() else 3)
        days = days_all[-int(lookback_days) :] if days_all else []
        stat = _net_income_stats(days)
        stats_check.update({"source": daily_csv.as_posix(), "lookback_days": int(lookback_days), "stats": stat})
        min_days = _to_int(stats_cfg.get("min_days", 10), 10)
        min_sharpe = _to_float(stats_cfg.get("min_sharpe_ann_proxy", 0.0), 0.0)
        min_dsr = stats_cfg.get("min_dsr_prob_sr_gt_0_proxy", None)
        if int(stat.get("n", 0) or 0) < int(min_days):
            stats_reasons.append(f"pnl_days={int(stat.get('n', 0) or 0)} need={int(min_days)}")
        if float(stat.get("sharpe_ann_proxy", 0.0) or 0.0) < float(min_sharpe):
            stats_reasons.append(f"sharpe_ann_proxy={float(stat.get('sharpe_ann_proxy', 0.0) or 0.0):.3f} need={float(min_sharpe):.3f}")
        if min_dsr is not None:
            dsr = stat.get("dsr_prob_sr_gt_0_proxy", None)
            if dsr is None:
                stats_reasons.append("dsr_prob_missing")
            elif float(dsr) < float(min_dsr):
                stats_reasons.append(f"dsr_prob_sr_gt_0_proxy={float(dsr):.4f} need={float(min_dsr):.4f}")
        if stats_reasons:
            ok = False
            reasons = [*reasons, *stats_reasons]
        checks["statistics"] = stats_check

    report = {
        "ok": ok,
        "ts_ms": int(time.time() * 1000),
        "date": date,
        "output_dir": output_dir.as_posix(),
        "cfg_path": cfg_path.as_posix(),
        "checks": checks,
        "reasons": reasons,
    }

    out_path = output_dir / "m17_a_to_b_gate_report.json"
    _write_json(out_path, report)
    print(json.dumps({"ok": ok, "report": out_path.as_posix(), "reasons": reasons[:12]}, ensure_ascii=False, indent=2))
    if not ok:
        raise SystemExit("M17 NO-GO")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
