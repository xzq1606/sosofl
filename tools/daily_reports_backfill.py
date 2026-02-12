from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _iter_dates(start_yyyymmdd: str, end_yyyymmdd: str) -> list[str]:
    try:
        s = datetime.strptime(start_yyyymmdd, "%Y%m%d").replace(tzinfo=timezone.utc)
        e = datetime.strptime(end_yyyymmdd, "%Y%m%d").replace(tzinfo=timezone.utc)
    except Exception:
        raise SystemExit("invalid date, need YYYYMMDD")
    if e < s:
        s, e = e, s
    out = []
    d = s
    while d <= e:
        out.append(d.strftime("%Y%m%d"))
        d = d + timedelta(days=1)
    return out


def _is_stub_daily_summary(obj: dict) -> bool:
    bf = obj.get("backfill", {}) if isinstance(obj.get("backfill", {}), dict) else {}
    return str(bf.get("kind", "") or "").strip().lower() == "stub"


def _to_bool_or_none(x) -> bool | None:
    if x is None:
        return None
    if isinstance(x, bool):
        return bool(x)
    return None


def _utc_day_bounds_ms(date_yyyymmdd: str) -> tuple[int, int]:
    d = datetime.strptime(date_yyyymmdd, "%Y%m%d").replace(tzinfo=timezone.utc)
    start_ms = int(d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    end_ms = int((d + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
    return start_ms, end_ms


def _find_production_gate_ok(run_dir: Path, date: str) -> tuple[bool | None, str | None]:
    start_ms, end_ms = _utc_day_bounds_ms(date)
    best = None
    best_ts = None
    base = run_dir / "acceptance_runs"
    if not base.exists():
        return None, None
    try:
        runs = sorted([p for p in base.iterdir() if p.is_dir()], key=lambda p: p.name, reverse=True)
    except Exception:
        runs = []
    for rdir in runs:
        p = rdir / "production_gate_report.json"
        if not p.exists():
            continue
        obj = _read_json(p)
        ts = obj.get("ts_ms", None)
        try:
            ts_i = int(ts) if ts is not None else 0
        except Exception:
            ts_i = 0
        if not (start_ms <= ts_i < end_ms):
            continue
        okv = obj.get("ok", None)
        okb = _to_bool_or_none(okv)
        if okb is None:
            continue
        if best_ts is None or ts_i >= best_ts:
            best_ts = ts_i
            best = (okb, p.as_posix())
    return best if best is not None else (None, None)


def _scan_evidence(run_dir: Path, date: str) -> dict:
    daily_reports = run_dir / "daily_reports"
    daily_beta_scans = run_dir / "daily_beta_scans"
    p_sum = daily_reports / f"daily_summary_{date}.json"
    cur = _read_json(p_sum) if p_sum.exists() else {}
    status = "missing"
    if p_sum.exists() and cur and not _is_stub_daily_summary(cur):
        status = "present"
    elif p_sum.exists() and cur and _is_stub_daily_summary(cur):
        status = "stub"

    beta_csv = daily_beta_scans / f"beta_scan_{date}.csv"
    wl_csv = daily_beta_scans / f"symbols_whitelist_{date}.csv"
    beta_ok = beta_csv.exists() and wl_csv.exists()

    p_m5 = daily_reports / f"m5_exec_quality_report_{date}.json"
    m5_obj = _read_json(p_m5) if p_m5.exists() else {}
    m5_ok = _to_bool_or_none(m5_obj.get("ok", None)) if m5_obj else None

    p_execq = run_dir / f"exec_quality_daily_{date}.json"
    execq_obj = _read_json(p_execq) if p_execq.exists() else {}
    execq_ok = _to_bool_or_none(execq_obj.get("ok", None)) if execq_obj else None

    p_apply = daily_reports / f"execute_plan_result_{date}.json"
    apply_obj = _read_json(p_apply) if p_apply.exists() else {}
    apply_ok = _to_bool_or_none(apply_obj.get("ok", None)) if apply_obj else None

    pg_ok, pg_ref = _find_production_gate_ok(run_dir, date)

    p_m16 = daily_reports / f"m16_phase_e_upgrade_report_{date}.json"
    m16_obj = _read_json(p_m16) if p_m16.exists() else {}
    m16_ok = _to_bool_or_none(m16_obj.get("ok", None)) if m16_obj else None

    p_m17 = daily_reports / f"m17_a_to_b_gate_report_{date}.json"
    m17_obj = _read_json(p_m17) if p_m17.exists() else {}
    m17_ok = _to_bool_or_none(m17_obj.get("ok", None)) if m17_obj else None

    core = {
        "beta_scan_ok": bool(beta_ok),
        "apply_plan_ok": apply_ok,
        "m5_exec_quality_report_ok": m5_ok,
        "exec_quality_ok": execq_ok,
        "production_gate_ok": pg_ok,
    }
    reconstructable = all(isinstance(core[k], bool) for k in ["apply_plan_ok", "m5_exec_quality_report_ok", "exec_quality_ok", "production_gate_ok"]) and bool(core["beta_scan_ok"])
    gate_ok = bool(core["beta_scan_ok"] and core["apply_plan_ok"] and core["m5_exec_quality_report_ok"] and core["exec_quality_ok"] and core["production_gate_ok"]) if reconstructable else None

    return {
        "date": str(date),
        "status": status,
        "paths": {
            "daily_summary": p_sum.as_posix(),
            "beta_scan_csv": beta_csv.as_posix(),
            "whitelist_csv": wl_csv.as_posix(),
            "m5_exec_quality_report": p_m5.as_posix(),
            "execute_plan_result": p_apply.as_posix(),
            "exec_quality_daily": p_execq.as_posix(),
            "m16_report": p_m16.as_posix(),
            "m17_report": p_m17.as_posix(),
            "production_gate_report": pg_ref,
        },
        "values": {
            "beta_scan_ok": bool(beta_ok),
            "apply_plan_ok": apply_ok,
            "m5_exec_quality_report_ok": m5_ok,
            "exec_quality_ok": execq_ok,
            "production_gate_ok": pg_ok,
            "phase_e_upgrade_gate_ok": m16_ok,
            "a_to_b_gate_ok": m17_ok,
            "gate_ok": gate_ok,
        },
        "reconstructable": bool(reconstructable),
    }


def _build_reconstructed_daily_summary(run_dir: Path, date: str, *, profile: str | None, evidence: dict, reason: str) -> dict:
    v = evidence.get("values", {}) if isinstance(evidence.get("values", {}), dict) else {}
    p = evidence.get("paths", {}) if isinstance(evidence.get("paths", {}), dict) else {}
    return {
        "date": str(date),
        "run_dir": run_dir.as_posix(),
        "profile": (str(profile).strip() if profile is not None else None),
        "apply_plan_ok": v.get("apply_plan_ok", None),
        "gate_ok": v.get("gate_ok", None),
        "production_gate_profile": None,
        "production_gate_ok": v.get("production_gate_ok", None),
        "beta_scan_ok": v.get("beta_scan_ok", None),
        "beta_scan_csv": (p.get("beta_scan_csv") if Path(str(p.get("beta_scan_csv", ""))).exists() else None) if p.get("beta_scan_csv") else None,
        "whitelist_csv": (p.get("whitelist_csv") if Path(str(p.get("whitelist_csv", ""))).exists() else None) if p.get("whitelist_csv") else None,
        "m5_exec_quality_report_ok": v.get("m5_exec_quality_report_ok", None),
        "exec_quality_ok": v.get("exec_quality_ok", None),
        "phase_e_upgrade_gate_ok": v.get("phase_e_upgrade_gate_ok", None),
        "phase_e_upgrade_gate_cfg": None,
        "phase_e_upgrade_gate_report": (p.get("m16_report") if Path(str(p.get("m16_report", ""))).exists() else None) if p.get("m16_report") else None,
        "phase_e_upgrade_gate_summary": None,
        "a_to_b_gate_ok": v.get("a_to_b_gate_ok", None),
        "a_to_b_gate_cfg": None,
        "a_to_b_gate_report": (p.get("m17_report") if Path(str(p.get("m17_report", ""))).exists() else None) if p.get("m17_report") else None,
        "b_stage_summary": (run_dir / "daily_reports" / f"b_stage_summary_{date}.json").as_posix(),
        "backfill": {"kind": "reconstructed", "ts_ms": _now_ms(), "reason": str(reason or "reconstructed_from_existing_artifacts"), "evidence": p},
    }


def _build_stub_daily_summary(run_dir: Path, date: str, *, profile: str | None, reason: str) -> dict:
    return {
        "date": str(date),
        "run_dir": run_dir.as_posix(),
        "profile": (str(profile).strip() if profile is not None else None),
        "apply_plan_ok": None,
        "gate_ok": None,
        "production_gate_profile": None,
        "production_gate_ok": None,
        "beta_scan_ok": None,
        "beta_scan_csv": None,
        "whitelist_csv": None,
        "m5_exec_quality_report_ok": None,
        "exec_quality_ok": None,
        "phase_e_upgrade_gate_ok": None,
        "phase_e_upgrade_gate_cfg": None,
        "phase_e_upgrade_gate_report": None,
        "phase_e_upgrade_gate_summary": None,
        "a_to_b_gate_ok": None,
        "a_to_b_gate_cfg": None,
        "a_to_b_gate_report": None,
        "b_stage_summary": (run_dir / "daily_reports" / f"b_stage_summary_{date}.json").as_posix(),
        "backfill": {
            "kind": "stub",
            "ts_ms": _now_ms(),
            "reason": str(reason or "historical_daily_gate_not_produced"),
        },
    }


def _build_stub_b_stage_summary(run_dir: Path, date: str) -> dict:
    env = dict(os.environ)
    return {
        "date": str(date),
        "run_dir": run_dir.as_posix(),
        "executor_mode": str(env.get("EXECUTOR_MODE", "") or "").strip() or None,
        "apply_execution_plan": str(env.get("APPLY_EXECUTION_PLAN", "") or "").strip() or None,
        "confirm_execute_plan": str(env.get("CONFIRM_EXECUTE_PLAN", "") or "").strip() or None,
        "binance_testnet": str(env.get("BINANCE_TESTNET", "") or "").strip() or None,
        "backfill": {"kind": "stub", "ts_ms": _now_ms(), "reason": "historical_daily_gate_not_produced"},
        "m17": {"ok": None, "reasons": [], "cfg_path": None},
        "window": {"mode": None, "window_hours": None, "start_ms": None, "end_ms": None},
        "alerts": {"critical": None, "total": None, "last_critical_ts_ms": None},
        "risk_events": {"halt_transitions": None, "only_reduce_transitions": None, "total": None, "last": None},
        "executor_events": {"count": None, "span_minutes": None, "age_minutes": None, "last_ts_ms": None},
        "paths": {"m17_report": None},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--start-date", required=True)
    ap.add_argument("--end-date", required=True)
    ap.add_argument("--mode", choices=["report", "stub", "reconstruct"], default="report")
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--reason", default="historical_daily_gate_not_produced")
    args = ap.parse_args(argv)

    run_dir_s = str(args.run_dir or "").strip() or str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip()
    if not run_dir_s:
        raise SystemExit("missing --run-dir/--output-dir/OUTPUT_DIR")
    run_dir = Path(run_dir_s).resolve()
    daily_reports = run_dir / "daily_reports"
    daily_reports.mkdir(parents=True, exist_ok=True)

    cfg = _read_json(run_dir / "phase_e_config.json")
    prof = str(cfg.get("profile", "") or "").strip() if isinstance(cfg, dict) else ""
    prof = prof or None

    dates = _iter_dates(str(args.start_date).strip(), str(args.end_date).strip())
    written = 0
    skipped = 0
    rows = []
    for ds in dates:
        p_sum = daily_reports / f"daily_summary_{ds}.json"
        ev = _scan_evidence(run_dir, ds)
        rows.append(ev)
        mode = str(args.mode)
        if mode == "report":
            continue
        if p_sum.exists() and not bool(args.overwrite):
            skipped += 1
            continue
        if mode == "stub":
            _write_json(daily_reports / f"b_stage_summary_{ds}.json", _build_stub_b_stage_summary(run_dir, ds))
            _write_json(p_sum, _build_stub_daily_summary(run_dir, ds, profile=prof, reason=str(args.reason)))
            written += 1
        elif mode == "reconstruct":
            if not bool(ev.get("reconstructable", False)):
                skipped += 1
                continue
            _write_json(p_sum, _build_reconstructed_daily_summary(run_dir, ds, profile=prof, evidence=ev, reason=str(args.reason)))
            written += 1

    out = {
        "ok": True,
        "run_dir": run_dir.as_posix(),
        "daily_reports_dir": daily_reports.as_posix(),
        "mode": str(args.mode),
        "window": {"start_date": dates[0] if dates else None, "end_date": dates[-1] if dates else None, "days": len(dates)},
        "written": int(written),
        "skipped": int(skipped),
        "stats": {
            "present": sum(1 for r in rows if str(r.get("status")) == "present"),
            "stub": sum(1 for r in rows if str(r.get("status")) == "stub"),
            "missing": sum(1 for r in rows if str(r.get("status")) == "missing"),
            "reconstructable": sum(1 for r in rows if bool(r.get("reconstructable", False))),
        },
        "days": rows,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
