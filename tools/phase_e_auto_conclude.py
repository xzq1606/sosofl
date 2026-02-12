from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, obj: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _output_dir(arg_output_dir: str) -> Path:
    if str(arg_output_dir or "").strip():
        return Path(str(arg_output_dir).strip()).resolve()
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir()).resolve()
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports").resolve()


def _age_sec(ts_ms: int | None) -> int | None:
    if ts_ms is None:
        return None
    try:
        ts = int(ts_ms)
    except Exception:
        return None
    if ts <= 0:
        return None
    return int(max(0, (_now_ms() - ts) // 1000))


def _parse_bool(x, default: bool = False) -> bool:
    if x is None:
        return bool(default)
    if isinstance(x, bool):
        return bool(x)
    s = str(x).strip().upper()
    if s in {"1", "TRUE", "YES", "Y", "ON"}:
        return True
    if s in {"0", "FALSE", "NO", "N", "OFF"}:
        return False
    return bool(default)


def _tier_rank(tier: str) -> int:
    t = str(tier or "").strip().upper()
    if t == "GO":
        return 2
    if t == "CAUTION":
        return 1
    if t == "NO_GO":
        return 0
    return -1


def _is_testnet_context(out_root: Path) -> bool:
    if _parse_bool(os.environ.get("BINANCE_TESTNET", None), False):
        return True
    od = str(out_root.as_posix() or "").lower()
    if "/phase_e_current" in od:
        return True
    secrets_file = str(os.environ.get("BINANCE_SECRETS_FILE", "") or "").strip().lower()
    if secrets_file.endswith("/binance.json") or secrets_file.endswith("\\binance.json"):
        return True
    return False


def _to_int(x, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return int(default)


def _pick_latest_daily_summary(daily_reports: Path) -> dict | None:
    best = None
    best_date = None
    for p in daily_reports.glob("daily_summary_*.json"):
        stem = p.stem
        if not stem.startswith("daily_summary_"):
            continue
        d = stem.replace("daily_summary_", "")
        if len(d) != 8 or (not d.isdigit()):
            continue
        if best_date is None or d > best_date:
            best_date = d
            best = p
    if best is None:
        return None
    obj = _read_json(best)
    if not isinstance(obj, dict):
        return None
    obj["_path"] = best.as_posix()
    obj["_date"] = best_date
    return obj


def _gate_evidence(
    out_root: Path,
    *,
    lookback_hours: float,
    keep_last: int,
    min_consecutive_go: int,
) -> dict:
    try:
        from tools.phase_e_production_gate_evidence import run as _run
    except Exception:
        from phase_e_production_gate_evidence import run as _run
    try:
        rep = _run(
            out_root.as_posix(),
            lookback_hours=float(lookback_hours),
            keep_last=int(keep_last),
            min_consecutive_go=int(min_consecutive_go),
            write_latest=False,
        )
    except Exception:
        rep = {}
    return rep if isinstance(rep, dict) else {}


def _format_utc(ts_ms: int | None) -> str | None:
    if not ts_ms:
        return None
    try:
        dt = datetime.fromtimestamp(int(ts_ms) / 1000.0, tz=timezone.utc)
    except Exception:
        return None
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def _conclude(out_root: Path, cfg: dict) -> dict:
    daily_reports = out_root / "daily_reports"
    daily = _pick_latest_daily_summary(daily_reports)

    gate = _gate_evidence(
        out_root,
        lookback_hours=float(cfg.get("lookback_hours", 24.0) or 24.0),
        keep_last=_to_int(cfg.get("keep_last", 400), 400),
        min_consecutive_go=_to_int(cfg.get("min_consecutive_go", 0), 0),
    )

    exec_res = _read_json(out_root / "execute_plan_result.json") or {}
    exec_ts = exec_res.get("ts_ms")
    exec_age = _age_sec(exec_ts) if exec_ts is not None else None
    dry_run = _parse_bool(exec_res.get("dry_run", None), default=False) if exec_res else None

    health = _read_json(out_root / "healthcheck.json") or {}
    health_ts = health.get("ts_ms")
    health_age = _age_sec(health_ts) if health_ts is not None else None
    pause_entries = _parse_bool(health.get("pause_entries", None), default=False) if health else None

    m16 = {}
    if isinstance(daily, dict):
        m16 = daily.get("phase_e_upgrade_gate_summary", {}) if isinstance(daily.get("phase_e_upgrade_gate_summary", {}), dict) else {}

    checks: dict[str, dict] = {}
    reasons: list[str] = []

    min_consecutive_go = _to_int(cfg.get("min_consecutive_go", 0), 0)
    gate_consecutive_go = _to_int(gate.get("consecutive_go", 0), 0)
    ok_by_consecutive = gate.get("ok_by_consecutive", None)
    if min_consecutive_go > 0:
        if ok_by_consecutive is True:
            checks["production_gate_consecutive_go"] = {"ok": True, "consecutive_go": gate_consecutive_go, "need": min_consecutive_go}
        else:
            checks["production_gate_consecutive_go"] = {"ok": False, "consecutive_go": gate_consecutive_go, "need": min_consecutive_go}
            reasons.append(f"production_gate_consecutive_go={gate_consecutive_go} need={min_consecutive_go}")

    require_exec_confirm = _parse_bool(cfg.get("require_execute_plan_confirm", True), True)
    max_exec_age = _to_int(cfg.get("max_execute_plan_age_sec", 3 * 3600), 3 * 3600)
    if require_exec_confirm:
        ok_exec = True
        if not exec_res:
            ok_exec = False
            reasons.append("missing_execute_plan_result")
        if dry_run is True:
            ok_exec = False
            reasons.append("execute_plan_dry_run=true")
        if exec_age is None:
            ok_exec = False
            reasons.append("execute_plan_ts_missing")
        elif exec_age > max_exec_age:
            ok_exec = False
            reasons.append(f"execute_plan_stale_age_sec={exec_age} cap={max_exec_age}")
        checks["execute_plan_confirmed"] = {"ok": bool(ok_exec), "dry_run": dry_run, "age_sec": exec_age, "cap_age_sec": max_exec_age}

    require_health_fresh = _parse_bool(cfg.get("require_healthcheck_fresh", True), True)
    max_health_age = _to_int(cfg.get("max_healthcheck_age_sec", 2 * 3600), 2 * 3600)
    if require_health_fresh:
        ok_h = True
        if not health:
            ok_h = False
            reasons.append("missing_healthcheck")
        if health_age is None:
            ok_h = False
            reasons.append("healthcheck_ts_missing")
        elif health_age > max_health_age:
            ok_h = False
            reasons.append(f"healthcheck_stale_age_sec={health_age} cap={max_health_age}")
        checks["healthcheck_fresh"] = {"ok": bool(ok_h), "age_sec": health_age, "cap_age_sec": max_health_age}

    require_pause_false = _parse_bool(cfg.get("require_pause_entries_false", True), True)
    if require_pause_false:
        ok_p = True
        if pause_entries is None:
            ok_p = False
            reasons.append("pause_entries_unknown")
        if pause_entries is True:
            ok_p = False
            reasons.append("pause_entries=true")
        checks["pause_entries_false"] = {"ok": bool(ok_p), "pause_entries": pause_entries}

    require_m16 = _parse_bool(cfg.get("require_m16_eligible_if_present", True), True)
    if require_m16:
        eligible = m16.get("eligible_for_upgrade", None)
        if eligible is True:
            checks["m16_eligible"] = {"ok": True, "eligible_for_upgrade": True, "blocking_reasons": m16.get("blocking_reasons", [])}
        elif eligible is False:
            checks["m16_eligible"] = {"ok": False, "eligible_for_upgrade": False, "blocking_reasons": m16.get("blocking_reasons", [])}
            blk = m16.get("blocking_reasons", [])
            if isinstance(blk, list) and blk:
                reasons.append("m16_blocking_reasons=" + ",".join([str(x) for x in blk[:12]]))
            else:
                reasons.append("m16_not_eligible")
        else:
            if daily is not None:
                checks["m16_eligible"] = {"ok": False, "eligible_for_upgrade": None}
                reasons.append("m16_summary_missing")
            else:
                checks["m16_eligible"] = {"ok": None, "eligible_for_upgrade": None}

    require_error_budget = _parse_bool(cfg.get("require_error_budget_not_frozen", False), False)
    error_budget_path = str(cfg.get("error_budget_report_path", "error_budget_report.json") or "error_budget_report.json").strip() or "error_budget_report.json"
    max_error_budget_age = _to_int(cfg.get("max_error_budget_age_sec", 6 * 3600), 6 * 3600)
    if require_error_budget:
        eb = _read_json(out_root / error_budget_path) or {}
        eb_ts = eb.get("ts_ms", None) if isinstance(eb, dict) else None
        eb_age = _age_sec(eb_ts) if eb_ts is not None else None
        freeze_change = _parse_bool((eb.get("freeze_change", None) if isinstance(eb, dict) else None), default=False)
        ok_eb = True
        if not eb:
            ok_eb = False
            reasons.append("missing_error_budget_report")
        if eb_age is None:
            ok_eb = False
            reasons.append("error_budget_ts_missing")
        elif eb_age > max_error_budget_age:
            ok_eb = False
            reasons.append(f"error_budget_stale_age_sec={eb_age} cap={max_error_budget_age}")
        if freeze_change is True:
            ok_eb = False
            reasons.append("error_budget_freeze_change=true")
        checks["error_budget_not_frozen"] = {"ok": bool(ok_eb), "freeze_change": freeze_change, "age_sec": eb_age, "cap_age_sec": max_error_budget_age}

    require_capital = _parse_bool(cfg.get("require_capital_readiness_allow", False), False)
    capital_path = str(cfg.get("capital_readiness_report_path", "capital_readiness_report.json") or "capital_readiness_report.json").strip() or "capital_readiness_report.json"
    max_capital_age = _to_int(cfg.get("max_capital_readiness_age_sec", 24 * 3600), 24 * 3600)
    if require_capital:
        cr = _read_json(out_root / capital_path) or {}
        cr_ts = cr.get("ts_ms", None) if isinstance(cr, dict) else None
        cr_age = _age_sec(cr_ts) if cr_ts is not None else None
        decision = str((cr.get("decision", "") if isinstance(cr, dict) else "") or "").strip().upper()
        ok_cr = True
        if not cr:
            ok_cr = False
            reasons.append("missing_capital_readiness_report")
        if cr_age is None:
            ok_cr = False
            reasons.append("capital_readiness_ts_missing")
        elif cr_age > max_capital_age:
            ok_cr = False
            reasons.append(f"capital_readiness_stale_age_sec={cr_age} cap={max_capital_age}")
        if decision and (not decision.startswith("ALLOW")):
            ok_cr = False
            reasons.append(f"capital_readiness_block decision={decision}")
        checks["capital_readiness_allow"] = {"ok": bool(ok_cr), "decision": decision or None, "age_sec": cr_age, "cap_age_sec": max_capital_age}

    require_pf = _parse_bool(cfg.get("require_pump_fade_gate_go", False), False)
    pf_path = str(cfg.get("pump_fade_gate_report_path", "pump_fade_gate_report.json") or "pump_fade_gate_report.json").strip() or "pump_fade_gate_report.json"
    max_pf_age = _to_int(cfg.get("max_pump_fade_gate_age_sec", 6 * 3600), 6 * 3600)
    min_pf_tier = str(cfg.get("min_pump_fade_tier", "GO") or "GO").strip().upper() or "GO"
    if require_pf:
        pf = _read_json(out_root / pf_path) or {}
        pf_ts = pf.get("ts_ms", None) if isinstance(pf, dict) else None
        pf_age = _age_sec(pf_ts) if pf_ts is not None else None
        pf_ok = _parse_bool((pf.get("ok", None) if isinstance(pf, dict) else None), default=False)
        pf_tier = str((pf.get("tier", "") if isinstance(pf, dict) else "") or "").strip().upper()
        ok_pf = True
        if not pf:
            ok_pf = False
            reasons.append("missing_pump_fade_gate_report")
        if pf_age is None:
            ok_pf = False
            reasons.append("pump_fade_gate_ts_missing")
        elif pf_age > max_pf_age:
            ok_pf = False
            reasons.append(f"pump_fade_gate_stale_age_sec={pf_age} cap={max_pf_age}")
        if not pf_ok:
            ok_pf = False
            reasons.append("pump_fade_gate_ok=false")
        if _tier_rank(pf_tier) < _tier_rank(min_pf_tier):
            ok_pf = False
            reasons.append(f"pump_fade_gate_tier={pf_tier} need>={min_pf_tier}")
        checks["pump_fade_gate_go"] = {"ok": bool(ok_pf), "tier": pf_tier or None, "age_sec": pf_age, "cap_age_sec": max_pf_age}

    ok = True
    for v in checks.values():
        if isinstance(v, dict) and v.get("ok") is False:
            ok = False
            break
    status = "READY_TO_UPGRADE" if ok and checks else ("INSUFFICIENT_DATA" if not checks else "HOLD_UPGRADE")
    action = "UPGRADE_OK" if status == "READY_TO_UPGRADE" else "HOLD_UPGRADE"

    out = {
        "schema": "phase_e_auto_conclude_v1",
        "ts_ms": _now_ms(),
        "ts_utc": _format_utc(_now_ms()),
        "output_dir": out_root.as_posix(),
        "status": status,
        "action": action,
        "reasons": reasons,
        "checks": checks,
        "evidence": {
            "production_gate": {
                "lookback_hours": float(cfg.get("lookback_hours", 24.0) or 24.0),
                "min_consecutive_go": min_consecutive_go,
                "consecutive_go": gate.get("consecutive_go"),
                "latest": gate.get("latest"),
                "last_failure": gate.get("last_failure"),
            },
            "execute_plan_result": {"path": (out_root / "execute_plan_result.json").as_posix(), "ts_ms": exec_ts, "age_sec": exec_age, "dry_run": dry_run},
            "healthcheck": {"path": (out_root / "healthcheck.json").as_posix(), "ts_ms": health_ts, "age_sec": health_age, "pause_entries": pause_entries},
            "error_budget_report": {"path": (out_root / error_budget_path).as_posix()} if require_error_budget else None,
            "capital_readiness_report": {"path": (out_root / capital_path).as_posix()} if require_capital else None,
            "pump_fade_gate_report": {"path": (out_root / pf_path).as_posix()} if require_pf else None,
            "daily_summary_latest": (daily if isinstance(daily, dict) else None),
        },
        "refs": {
            "decision_bundle": (out_root / "decision_bundle.json").as_posix(),
            "decision_summary_md": (out_root / "decision_summary.md").as_posix(),
            "daily_reports": (out_root / "daily_reports").as_posix(),
            "error_budget_report": (out_root / error_budget_path).as_posix(),
            "capital_readiness_report": (out_root / capital_path).as_posix(),
            "pump_fade_gate_report": (out_root / pf_path).as_posix(),
        },
    }
    return out


def _render_md(rep: dict) -> str:
    status = str(rep.get("status", "") or "")
    action = str(rep.get("action", "") or "")
    reasons = rep.get("reasons", []) if isinstance(rep.get("reasons", []), list) else []
    checks = rep.get("checks", {}) if isinstance(rep.get("checks", {}), dict) else {}
    ev = rep.get("evidence", {}) if isinstance(rep.get("evidence", {}), dict) else {}
    gate = ev.get("production_gate", {}) if isinstance(ev.get("production_gate", {}), dict) else {}
    exe = ev.get("execute_plan_result", {}) if isinstance(ev.get("execute_plan_result", {}), dict) else {}
    hc = ev.get("healthcheck", {}) if isinstance(ev.get("healthcheck", {}), dict) else {}
    eb = ev.get("error_budget_report", {}) if isinstance(ev.get("error_budget_report", {}), dict) else {}
    cr = ev.get("capital_readiness_report", {}) if isinstance(ev.get("capital_readiness_report", {}), dict) else {}
    pf = ev.get("pump_fade_gate_report", {}) if isinstance(ev.get("pump_fade_gate_report", {}), dict) else {}
    daily = ev.get("daily_summary_latest", {}) if isinstance(ev.get("daily_summary_latest", {}), dict) else {}
    date = daily.get("_date")
    lines = []
    lines.append("# Phase E 自动结论（升级资格）")
    lines.append("")
    lines.append(f"- status: {status}")
    lines.append(f"- action: {action}")
    if date:
        lines.append(f"- latest_daily_date: {date}")
    lines.append("")
    lines.append("## 关键证据")
    lines.append(f"- production_gate consecutive_go: {gate.get('consecutive_go')} need: {gate.get('min_consecutive_go')}")
    lines.append(f"- execute_plan dry_run: {exe.get('dry_run')} age_sec: {exe.get('age_sec')}")
    lines.append(f"- healthcheck pause_entries: {hc.get('pause_entries')} age_sec: {hc.get('age_sec')}")
    if eb:
        lines.append(f"- error_budget_report: {eb.get('path')}")
    if cr:
        lines.append(f"- capital_readiness_report: {cr.get('path')}")
    if pf:
        lines.append(f"- pump_fade_gate_report: {pf.get('path')}")
    lines.append("")
    lines.append("## 判定细项")
    for k in sorted(checks.keys()):
        v = checks.get(k, {})
        if isinstance(v, dict):
            ok = v.get("ok")
            lines.append(f"- {k}: {ok}")
        else:
            lines.append(f"- {k}: {v}")
    lines.append("")
    lines.append("## 原因（若 HOLD/NO）")
    if reasons:
        for r in reasons[:40]:
            lines.append(f"- {r}")
    else:
        lines.append("- (empty)")
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/phase_e_auto_conclude_policy.json")
    ap.add_argument("--write-alert", action="store_true")
    ap.add_argument("--write-latest", action="store_true")
    args = ap.parse_args()

    out_root = _output_dir(str(args.output_dir))
    cfg_path = Path(str(args.cfg or "").strip() or "configs/phase_e_auto_conclude_policy.json").resolve()
    cfg = _read_json(cfg_path) if cfg_path.exists() else None
    cfg = cfg if isinstance(cfg, dict) else {}
    cfg["_cfg_path"] = cfg_path.as_posix()
    if _is_testnet_context(out_root):
        cfg["min_consecutive_go"] = 0
        cfg["require_m16_eligible_if_present"] = False
        cfg["require_error_budget_not_frozen"] = False
        cfg["require_capital_readiness_allow"] = False
        cfg["require_pump_fade_gate_go"] = False

    rep = _conclude(out_root, cfg)
    rep["cfg_path"] = cfg_path.as_posix()

    daily_reports = out_root / "daily_reports"
    latest_json = daily_reports / "phase_e_auto_conclude_latest.json"
    latest_md = daily_reports / "phase_e_auto_conclude_latest.md"
    if bool(args.write_latest):
        _write_json(latest_json, rep)
        latest_md.write_text(_render_md(rep), encoding="utf-8")

    if bool(args.write_alert):
        status = str(rep.get("status", "") or "")
        sev = "INFO" if status == "READY_TO_UPGRADE" else "WARNING"
        note = "READY_TO_UPGRADE" if status == "READY_TO_UPGRADE" else status
        _append_jsonl(
            out_root / "alerts.jsonl",
            {
                "ts_ms": rep.get("ts_ms"),
                "kind": "phase_e_auto_conclude",
                "severity": sev,
                "status": "GO" if status == "READY_TO_UPGRADE" else "NO_GO",
                "note": note,
                "auto_conclude_path": latest_json.as_posix(),
                "reasons": rep.get("reasons", []),
            },
        )

    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if str(rep.get("status", "")).upper() == "READY_TO_UPGRADE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
