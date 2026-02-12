from __future__ import annotations

import argparse
import json
import os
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


def _utc_day_window_ms(date_yyyymmdd: str) -> tuple[int, int]:
    d = datetime.strptime(date_yyyymmdd, "%Y%m%d").replace(tzinfo=timezone.utc)
    start = int(d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    end = int((d + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    return start, end


def _tail_jsonl(path: Path, max_lines: int = 200000) -> list:
    try:
        from tools.soak_summary import _tail_jsonl as _tail

        return _tail(path, max_lines=max_lines)
    except Exception:
        return []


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


def _load_profile(profile_name: str) -> tuple[dict, str | None]:
    name = str(profile_name or "").strip()
    if not name:
        return {}, None
    try:
        from tools.runtime_env import get_repo_root, load_profile
    except Exception:
        from runtime_env import get_repo_root, load_profile

    prof = load_profile(name)
    if not isinstance(prof, dict):
        prof = {}
    root = get_repo_root()
    return prof, (root / "configs" / "profiles" / f"{name}.json").as_posix()


def _apply_profile_kpi_thresholds(cfg: dict, prof: dict) -> tuple[dict, dict]:
    kpi = prof.get("kpi_thresholds", {}) if isinstance(prof.get("kpi_thresholds", {}), dict) else {}
    if not kpi:
        return cfg, {"applied": False}

    eff = json.loads(json.dumps(cfg or {}, ensure_ascii=False))
    st = eff.get("stability", {}) if isinstance(eff.get("stability", {}), dict) else {}
    ex = eff.get("exec_quality", {}) if isinstance(eff.get("exec_quality", {}), dict) else {}
    rk = eff.get("risk_events", {}) if isinstance(eff.get("risk_events", {}), dict) else {}

    if "min_consecutive_gate_ok_days" in kpi:
        st["required_consecutive_days"] = _to_int(kpi.get("min_consecutive_gate_ok_days", 5), 5)
    if "max_m5_error_rate" in kpi:
        ex["error_rate_cap"] = _to_float(kpi.get("max_m5_error_rate", 0.01), 0.01)
    if "max_m5_slippage_bps" in kpi:
        ex["slippage_mean_bps_cap"] = _to_float(kpi.get("max_m5_slippage_bps", 10.0), 10.0)
    if "max_only_reduce_per_day" in kpi:
        rk["only_reduce_transitions_cap"] = _to_int(kpi.get("max_only_reduce_per_day", 2), 2)
    if bool(kpi.get("halt_count_must_be_zero", False)):
        rk["halt_transitions_cap"] = 0

    eff["stability"] = st
    eff["exec_quality"] = ex
    eff["risk_events"] = rk
    return eff, {"applied": True, "kpi_thresholds": kpi}


def _check_stability(daily_reports: Path, latest_date: str, cfg: dict) -> tuple[bool, dict, list[str]]:
    st = cfg.get("stability", {}) if isinstance(cfg.get("stability", {}), dict) else {}
    need = _to_int(st.get("required_consecutive_days", 5), 5)
    field = str(st.get("field", "gate_ok") or "gate_ok").strip() or "gate_ok"
    require_calendar = bool(st.get("require_calendar_consecutive", True))

    try:
        d0 = datetime.strptime(latest_date, "%Y%m%d")
    except Exception:
        return False, {"latest_date": latest_date, "need": need, "field": field}, ["invalid_latest_date"]

    checks = []
    missing = []
    bad = []
    for i in range(max(0, need)):
        di = d0 - timedelta(days=i)
        ds = di.strftime("%Y%m%d")
        p = daily_reports / f"daily_summary_{ds}.json"
        if not p.exists():
            missing.append(ds)
            checks.append({"date": ds, "present": False, "ok": False, "file": p.as_posix()})
            continue
        obj = _read_json(p)
        bf = obj.get("backfill", {}) if isinstance(obj.get("backfill", {}), dict) else {}
        if str(bf.get("kind", "") or "").strip().lower() == "stub":
            missing.append(ds)
            checks.append({"date": ds, "present": False, "ok": False, "file": p.as_posix(), "note": "backfill_stub"})
            continue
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
    return ok, detail, reasons


def _scan_executor_errors(output_dir: Path, start_ms: int, end_ms: int) -> dict:
    p = output_dir / "executor_events.jsonl"
    rows = _tail_jsonl(p, max_lines=200000)
    order_error = 0
    final_state = 0
    algo_order_sent = 0
    for r in rows:
        if not isinstance(r, dict):
            continue
        ts = _to_int(r.get("ts_ms", 0), 0)
        if not (start_ms <= ts < end_ms):
            continue
        k = str(r.get("kind", "") or "").strip()
        if k == "ORDER_ERROR":
            order_error += 1
        if k == "ORDER_FINAL_STATE":
            final_state += 1
        if k == "ALGO_ORDER_SENT":
            algo_order_sent += 1
    return {
        "path": p.as_posix(),
        "present": p.exists(),
        "order_error_count": int(order_error),
        "order_final_state_count": int(final_state),
        "algo_order_sent_count": int(algo_order_sent),
    }


def _check_exec_quality(output_dir: Path, date: str, cfg: dict, window: tuple[int, int]) -> tuple[bool, dict, list[str]]:
    th = cfg.get("exec_quality", {}) if isinstance(cfg.get("exec_quality", {}), dict) else {}
    cap_err = _to_float(th.get("error_rate_cap", 0.01), 0.01)
    cap_slip = _to_float(th.get("slippage_mean_bps_cap", 10.0), 10.0)
    min_samples = _to_int(th.get("min_exec_samples", 0), 0)

    daily_reports = output_dir / "daily_reports"
    m5_dated = daily_reports / f"m5_exec_quality_report_{date}.json"
    m5_path = m5_dated if m5_dated.exists() else (output_dir / "m5_exec_quality_report.json")
    m5 = _read_json(m5_path) if m5_path.exists() else {}
    counts = m5.get("counts", {}) if isinstance(m5.get("counts", {}), dict) else {}
    adverse = m5.get("adverse_slippage_bps", {}) if isinstance(m5.get("adverse_slippage_bps", {}), dict) else {}
    orders = _to_int(counts.get("orders", 0), 0)
    slip_mean = _to_float(adverse.get("mean", 0.0), 0.0)

    start_ms, end_ms = window
    ev = _scan_executor_errors(output_dir, start_ms=start_ms, end_ms=end_ms)
    denom = max(int(orders), int(ev.get("order_final_state_count", 0) or 0), int(ev.get("algo_order_sent_count", 0) or 0))
    err = int(ev.get("order_error_count", 0) or 0)
    err_rate = (float(err) / float(denom)) if denom > 0 else 0.0

    ok = bool(err_rate < cap_err and slip_mean < cap_slip)
    reasons: list[str] = []
    if int(min_samples) > 0 and int(denom) < int(min_samples):
        ok = False
        reasons.append(f"exec_samples={int(denom)} need>={int(min_samples)}")
    if not (err_rate < cap_err):
        reasons.append(f"error_rate={err_rate:.6f} cap={cap_err:.6f}")
    if not (slip_mean < cap_slip):
        reasons.append(f"slippage_mean_bps={slip_mean:.4f} cap={cap_slip:.4f}")

    detail = {
        "thresholds": {"error_rate_cap": cap_err, "slippage_mean_bps_cap": cap_slip, "min_exec_samples": int(min_samples)},
        "metrics": {
            "orders_count": int(orders),
            "order_error_count": int(err),
            "order_final_state_count": int(ev.get("order_final_state_count", 0) or 0),
            "exec_samples": int(denom),
            "error_rate": float(err_rate),
            "slippage_mean_bps": float(slip_mean),
        },
        "sources": {
            "m5_exec_quality_report": m5_path.as_posix() if m5_path.exists() else None,
            "executor_events": ev.get("path"),
            "window": {"start_ms": int(start_ms), "end_ms": int(end_ms)},
        },
    }
    return ok, detail, reasons


def _check_risk_events(output_dir: Path, cfg: dict, window: tuple[int, int]) -> tuple[bool, dict, list[str]]:
    rcfg = cfg.get("risk_events", {}) if isinstance(cfg.get("risk_events", {}), dict) else {}
    cap_or = _to_int(rcfg.get("only_reduce_transitions_cap", 2), 2)
    cap_halt = _to_int(rcfg.get("halt_transitions_cap", 0), 0)
    ignore_or_prefixes = rcfg.get("ignore_only_reduce_reason_prefixes", ["ops_pause"])
    ignore_or_substrings = rcfg.get("ignore_only_reduce_reason_substrings", ["FORCED"])
    if not isinstance(ignore_or_prefixes, list):
        ignore_or_prefixes = ["ops_pause"]
    if not isinstance(ignore_or_substrings, list):
        ignore_or_substrings = ["FORCED"]
    start_ms, end_ms = window

    p = output_dir / "risk_events.jsonl"
    rows = _tail_jsonl(p, max_lines=200000)
    or_n = 0
    or_raw = 0
    or_ignored = 0
    ignored_by_reason: dict[str, int] = {}
    halt_n = 0
    last = None
    for r in rows:
        if not isinstance(r, dict):
            continue
        ts = _to_int(r.get("ts_ms", 0), 0)
        if not (start_ms <= ts < end_ms):
            continue
        nm = str(r.get("new_mode", "") or "").upper()
        if nm == "ONLY_REDUCE":
            or_raw += 1
            reason = str(r.get("reason", "") or "")
            rr = reason.strip()
            rr_l = rr.lower()
            ignore = False
            for pref in ignore_or_prefixes:
                pfx = str(pref or "").strip().lower()
                if pfx and rr_l.startswith(pfx):
                    ignore = True
                    break
            if not ignore:
                for sub in ignore_or_substrings:
                    ss = str(sub or "").strip()
                    if ss and (ss.lower() in rr_l):
                        ignore = True
                        break
            if ignore:
                or_ignored += 1
                key = rr[:200]
                ignored_by_reason[key] = int(ignored_by_reason.get(key, 0) or 0) + 1
            else:
                or_n += 1
        if nm == "HALT":
            halt_n += 1
        last = {"ts_ms": ts, "new_mode": nm, "reason": str(r.get("reason", "") or "")[:200]}

    ok = bool(or_n <= cap_or and halt_n <= cap_halt)
    reasons: list[str] = []
    if or_n > cap_or:
        reasons.append(f"only_reduce_transitions={or_n} cap={cap_or}")
    if halt_n > cap_halt:
        reasons.append(f"halt_transitions={halt_n} cap={cap_halt}")

    detail = {
        "thresholds": {"only_reduce_transitions_cap": cap_or, "halt_transitions_cap": cap_halt},
        "metrics": {
            "only_reduce_transitions": int(or_n),
            "only_reduce_transitions_raw": int(or_raw),
            "only_reduce_transitions_ignored": int(or_ignored),
            "only_reduce_ignored_reasons_top": sorted(
                [{"reason": k, "count": int(v)} for k, v in ignored_by_reason.items()],
                key=lambda x: int(x.get("count", 0) or 0),
                reverse=True,
            )[:10],
            "halt_transitions": int(halt_n),
            "last": last,
        },
        "sources": {"risk_events": p.as_posix(), "window": {"start_ms": int(start_ms), "end_ms": int(end_ms)}},
    }
    return ok, detail, reasons


def _check_pump_fade_gate(output_dir: Path, cfg: dict, window: tuple[int, int]) -> tuple[bool, dict, list[str]]:
    pf = cfg.get("pump_fade_gate", {}) if isinstance(cfg.get("pump_fade_gate", {}), dict) else {}
    enabled = bool(pf.get("enabled", False))
    if not enabled:
        return True, {"enabled": False}, []

    p = output_dir / str(pf.get("path", "pump_fade_gate_report.json") or "pump_fade_gate_report.json")
    obj = _read_json(p) if p.exists() else {}
    ok = bool(obj.get("ok", False)) if isinstance(obj, dict) and obj else False
    ts = _to_int((obj or {}).get("ts_ms", 0), 0)
    start_ms, end_ms = window
    fresh = bool(ts > 0 and start_ms <= ts < end_ms)

    reasons: list[str] = []
    if not p.exists():
        reasons.append("missing_pump_fade_gate_report")
    if p.exists() and not ok:
        reasons.append("pump_fade_gate_not_ok")
    if p.exists() and not fresh:
        reasons.append("pump_fade_gate_not_in_window")

    detail = {
        "enabled": True,
        "path": p.as_posix(),
        "present": bool(p.exists()),
        "ok": bool(ok),
        "ts_ms": int(ts) if ts > 0 else None,
        "window": {"start_ms": int(start_ms), "end_ms": int(end_ms)},
        "reasons": (obj or {}).get("reasons", []) if isinstance((obj or {}).get("reasons", []), list) else [],
        "decision_weight_mult": (obj or {}).get("decision_weight_mult", None),
    }
    return bool(p.exists() and ok and fresh), detail, reasons


def _check_consecutive_production_gate_ok(output_dir: Path, cfg: dict) -> tuple[bool, dict, list[str]]:
    pcfg = cfg.get("production_gate", {}) if isinstance(cfg.get("production_gate", {}), dict) else {}
    need = _to_int(pcfg.get("required_consecutive_ok_runs", 0), 0)
    if need <= 0:
        return True, {"enabled": False, "required_consecutive_ok_runs": int(need)}, []

    runs_dir = output_dir / "acceptance_runs"
    if not runs_dir.exists():
        return False, {"enabled": True, "required_consecutive_ok_runs": int(need), "runs_dir": runs_dir.as_posix()}, ["missing_acceptance_runs_dir"]

    require_profile_match = bool(pcfg.get("require_profile_match", False))
    expected_profile = str(pcfg.get("profile", "") or "").strip()
    items = sorted([p for p in runs_dir.iterdir() if p.is_dir()], key=lambda x: x.name, reverse=True)

    checks: list[dict] = []
    bad: list[str] = []
    missing: list[str] = []
    profile_mismatch: list[str] = []
    scanned = 0
    for d in items:
        if len(checks) >= need:
            break
        scanned += 1
        if scanned > max(need * 40, 200):
            break
        rep = d / "production_gate_report.json"
        if not rep.exists():
            missing.append(d.name)
            continue
        obj = _read_json(rep)
        ok = bool(obj.get("ok", False))
        prof = str(obj.get("profile", "") or "")
        if require_profile_match and expected_profile and (prof != expected_profile):
            ok = False
            profile_mismatch.append(d.name)
        if not ok:
            bad.append(d.name)
        checks.append({"run_id": d.name, "present": True, "ok": ok, "profile": prof, "report": rep.as_posix()})

    ok_all = (len(checks) >= need) and all(bool(x.get("ok", False)) for x in checks[:need])
    reasons: list[str] = []
    if len(checks) < need and missing:
        reasons.append("missing_production_gate_reports=" + ",".join(missing[:20]))
    if profile_mismatch:
        reasons.append("production_gate_profile_mismatch=" + ",".join(profile_mismatch[:20]))
    if bad and not missing and not profile_mismatch:
        reasons.append("production_gate_not_ok_runs=" + ",".join(bad[:20]))

    detail = {
        "enabled": True,
        "required_consecutive_ok_runs": int(need),
        "runs_dir": runs_dir.as_posix(),
        "require_profile_match": bool(require_profile_match),
        "expected_profile": expected_profile if expected_profile else None,
        "checks": checks,
        "missing_reports": missing[:40],
        "scanned": int(scanned),
    }
    return ok_all, detail, reasons


def _check_execute_plan_confirmation(output_dir: Path, cfg: dict, now_ms: int) -> tuple[bool, dict, list[str]]:
    ecfg = cfg.get("execute_plan_confirmation", {}) if isinstance(cfg.get("execute_plan_confirmation", {}), dict) else {}
    enabled = bool(ecfg.get("enabled", False))
    if not enabled:
        return True, {"enabled": False}, []

    max_age_sec = _to_int(ecfg.get("max_age_sec", 86400), 86400)
    require_dry_run_false = bool(ecfg.get("require_dry_run_false", True))
    require_mode_in = ecfg.get("require_mode_in", ["TESTNET_LIVE", "LIVE", "PROD", "PRODUCTION"])
    if not isinstance(require_mode_in, list):
        require_mode_in = ["TESTNET_LIVE", "LIVE", "PROD", "PRODUCTION"]
    require_mode_in = [str(x or "").strip().upper() for x in require_mode_in if str(x or "").strip()]

    p = output_dir / "execute_plan_result.json"
    if not p.exists():
        return False, {"enabled": True, "path": p.as_posix(), "present": False}, ["missing_execute_plan_result"]
    obj = _read_json(p)
    ts_ms = _to_int(obj.get("ts_ms", 0), 0)
    dry_run = bool(obj.get("dry_run", False))
    mode = str(obj.get("mode", "") or "").strip().upper()
    age_sec = int(max(0, int(now_ms) - int(ts_ms)) / 1000) if ts_ms > 0 else None

    ok = True
    reasons: list[str] = []
    if ts_ms <= 0:
        ok = False
        reasons.append("execute_plan_result_missing_ts_ms")
    if age_sec is not None and age_sec > int(max_age_sec):
        ok = False
        reasons.append(f"execute_plan_result_too_old age_sec={int(age_sec)} max_age_sec={int(max_age_sec)}")
    if require_dry_run_false and dry_run:
        ok = False
        reasons.append("execute_plan_result_dry_run_true")
    if require_mode_in and (mode not in set(require_mode_in)):
        ok = False
        reasons.append("execute_plan_result_unexpected_mode=" + mode)

    detail = {
        "enabled": True,
        "path": p.as_posix(),
        "present": True,
        "thresholds": {"max_age_sec": int(max_age_sec), "require_dry_run_false": bool(require_dry_run_false), "require_mode_in": require_mode_in},
        "metrics": {"ts_ms": int(ts_ms) if ts_ms > 0 else None, "age_sec": age_sec, "dry_run": bool(dry_run), "mode": mode},
    }
    return ok, detail, reasons


def _check_artifact_freshness(output_dir: Path, cfg: dict, now_ms: int) -> tuple[bool, dict, list[str]]:
    fcfg = cfg.get("freshness", {}) if isinstance(cfg.get("freshness", {}), dict) else {}
    enabled = bool(fcfg.get("enabled", False))
    max_by_path = fcfg.get("max_age_sec_by_path", {})
    if not enabled or not isinstance(max_by_path, dict) or not max_by_path:
        return True, {"enabled": False}, []

    checks: list[dict] = []
    reasons: list[str] = []
    ok_all = True
    for rel_path, cap in max_by_path.items():
        rp = str(rel_path or "").strip()
        if not rp:
            continue
        cap_sec = _to_int(cap, 0)
        if cap_sec <= 0:
            continue
        p = (output_dir / rp).resolve()
        if not p.exists():
            ok_all = False
            reasons.append("missing_artifact=" + rp)
            checks.append({"path": rp, "present": False, "ok": False, "max_age_sec": int(cap_sec)})
            continue
        age_sec = int(max(0, now_ms - int(p.stat().st_mtime * 1000)) / 1000)
        ok = bool(age_sec <= int(cap_sec))
        if not ok:
            ok_all = False
            reasons.append(f"stale_artifact={rp} age_sec={age_sec} max_age_sec={int(cap_sec)}")
        checks.append({"path": rp, "present": True, "ok": ok, "age_sec": int(age_sec), "max_age_sec": int(cap_sec)})

    detail = {"enabled": True, "checks": checks}
    return ok_all, detail, reasons


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="")
    ap.add_argument("--profile", default="")
    ap.add_argument("--date", default="")
    args = ap.parse_args()

    output_dir = Path(str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip()).resolve()
    if str(args.cfg or "").strip():
        cfg_path = Path(str(args.cfg)).resolve()
    else:
        cfg_env = str(os.environ.get("M16_CFG", "") or "").strip() or str(os.environ.get("PHASE_E_UPGRADE_GATE_CFG", "") or "").strip()
        cfg_path = Path(cfg_env).resolve() if cfg_env else (Path(__file__).resolve().parents[1] / "configs" / "m16_phase_e_upgrade_acceptance.json")
    cfg_base = _read_json(cfg_path) if cfg_path.exists() else {}

    profile = str(args.profile or "").strip() or str(os.environ.get("ACCEPTANCE_PROFILE", "") or "").strip()
    prof, prof_path = _load_profile(profile) if profile else ({}, None)
    cfg, overlay = _apply_profile_kpi_thresholds(cfg_base, prof)

    daily_reports = output_dir / "daily_reports"
    date = str(args.date or "").strip() or _pick_latest_daily_date(daily_reports) or datetime.utcnow().strftime("%Y%m%d")

    now_ms = int(time.time() * 1000)
    start_ms, end_ms = _utc_day_window_ms(date)
    if int(end_ms) > int(now_ms) + 60_000:
        end_ms = int(now_ms)
        start_ms = int(now_ms) - 24 * 3600 * 1000
    if int(start_ms) >= int(end_ms):
        end_ms = int(now_ms)
        start_ms = int(now_ms) - 24 * 3600 * 1000
    st_ok, st_detail, st_reasons = _check_stability(daily_reports=daily_reports, latest_date=date, cfg=cfg)
    ex_ok, ex_detail, ex_reasons = _check_exec_quality(output_dir=output_dir, date=date, cfg=cfg, window=(start_ms, end_ms))
    rk_ok, rk_detail, rk_reasons = _check_risk_events(output_dir=output_dir, cfg=cfg, window=(start_ms, end_ms))
    pf_ok, pf_detail, pf_reasons = _check_pump_fade_gate(output_dir=output_dir, cfg=cfg, window=(start_ms, end_ms))
    pg_ok, pg_detail, pg_reasons = _check_consecutive_production_gate_ok(output_dir=output_dir, cfg=cfg)
    ep_ok, ep_detail, ep_reasons = _check_execute_plan_confirmation(output_dir=output_dir, cfg=cfg, now_ms=now_ms)
    fr_ok, fr_detail, fr_reasons = _check_artifact_freshness(output_dir=output_dir, cfg=cfg, now_ms=now_ms)

    ok = bool(st_ok and ex_ok and rk_ok and pf_ok and pg_ok and ep_ok and fr_ok)
    reasons = [*st_reasons, *ex_reasons, *rk_reasons, *pf_reasons, *pg_reasons, *ep_reasons, *fr_reasons]
    report = {
        "ok": ok,
        "ts_ms": now_ms,
        "date": date,
        "output_dir": output_dir.as_posix(),
        "cfg_path": cfg_path.as_posix(),
        "profile": profile,
        "profile_path": prof_path,
        "cfg_overlay": overlay,
        "checks": {
            "stability": st_detail,
            "exec_quality": ex_detail,
            "risk_events": rk_detail,
            "pump_fade_gate": pf_detail,
            "production_gate": pg_detail,
            "execute_plan_confirmation": ep_detail,
            "freshness": fr_detail,
        },
        "reasons": reasons,
        "summary": {
            "eligible_for_upgrade": bool(ok),
            "blocking_reasons": reasons[:12],
        },
    }

    out_path = output_dir / "m16_phase_e_upgrade_report.json"
    _write_json(out_path, report)
    print(json.dumps({"ok": ok, "report": out_path.as_posix(), "reasons": reasons[:12]}, ensure_ascii=False, indent=2))
    if not ok:
        raise SystemExit("M16 NO-GO")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
