from __future__ import annotations

import argparse
import datetime
import json
import os
import time
from pathlib import Path


from tools.action_protocol import SuggestedActionName, make_suggested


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


def _tail_lines(path: Path, max_lines: int, *, max_bytes: int = 4 * 1024 * 1024) -> list[str]:
    if not path.exists():
        return []
    try:
        size = int(path.stat().st_size or 0)
    except Exception:
        size = 0
    start = 0
    if size > int(max_bytes):
        start = max(0, size - int(max_bytes))
    try:
        with path.open("rb") as f:
            if start:
                f.seek(start)
            b = f.read()
    except Exception:
        return []
    try:
        text = b.decode("utf-8")
    except Exception:
        text = b.decode("utf-8", errors="ignore")
    lines = text.splitlines()
    if int(max_lines) <= 0:
        return []
    return lines[-int(max_lines) :] if len(lines) > int(max_lines) else lines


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


def _latest_jsonl_ts_ms(rows: list[dict]) -> int | None:
    best = None
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        ts = _safe_int(r.get("ts_ms", 0), 0)
        if ts > 0 and (best is None or ts >= int(best)):
            best = int(ts)
    return int(best) if best is not None else None


def _latest_income_time_ms(rows: list[dict]) -> int | None:
    best = None
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        ts = _safe_int(r.get("time", 0), 0)
        if ts > 0 and (best is None or ts >= int(best)):
            best = int(ts)
    return int(best) if best is not None else None


def _daily_summary_days(daily_dir: Path) -> list[str]:
    import re

    base = Path(daily_dir)
    if not base.exists() or not base.is_dir():
        return []
    pat = re.compile(r"^daily_summary_(\d{8})\.json$")
    days: set[str] = set()
    for p in base.glob("daily_summary_*.json"):
        m = pat.match(p.name)
        if m:
            days.add(m.group(1))
    return sorted(days)


def _is_stub_daily_summary(path: Path) -> bool:
    try:
        obj = json.loads(_read_text(path))
    except Exception:
        return False
    if not isinstance(obj, dict):
        return False
    bf = obj.get("backfill", {}) if isinstance(obj.get("backfill", {}), dict) else {}
    return str(bf.get("kind", "") or "").strip().lower() == "stub"


def _latest_production_gate_report(out_root: Path) -> tuple[dict | None, str | None]:
    st = _read_json(out_root / "acceptance_state.json") or {}
    run_id = str(st.get("current_run_id", "") or "").strip()
    if run_id:
        rep = _read_json(out_root / "acceptance_runs" / run_id / "production_gate_report.json")
        if isinstance(rep, dict) and rep:
            return rep, (out_root / "acceptance_runs" / run_id / "production_gate_report.json").as_posix()
    base = out_root / "acceptance_runs"
    if not base.exists() or not base.is_dir():
        return None, None
    runs = sorted([p for p in base.iterdir() if p.is_dir()], key=lambda x: x.name, reverse=True)
    for r in runs[:40]:
        rep = _read_json(r / "production_gate_report.json")
        if isinstance(rep, dict) and rep:
            return rep, (r / "production_gate_report.json").as_posix()
    return None, None


def _event_sig(items: list[dict]) -> str:
    parts: list[str] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        parts.append("|".join([str(it.get("code", "")), str(it.get("status", "")), str(it.get("detail", ""))]))
    return "\n".join(sorted([p for p in parts if p.strip()]))


def _should_emit_alerts(state_path: Path, sig: str, *, min_interval_sec: int) -> bool:
    prev = _read_json(state_path) if state_path.exists() else {}
    prev_sig = str(prev.get("sig", "") or "")
    prev_ts = _safe_int(prev.get("ts_ms", 0), 0)
    now = _now_ms()
    if sig and sig == prev_sig and prev_ts > 0 and (now - prev_ts) < int(min_interval_sec) * 1000:
        return False
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps({"ts_ms": now, "sig": sig}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return True


def build_continuity_report(
    out_root: Path,
    *,
    window_minutes: int,
    contracts_cfg: str,
    max_gate_age_sec: int,
    max_events_age_sec: int,
    income_stale_cap_sec: int = 3 * 24 * 3600,
    require_decision_bundle: bool = True,
) -> dict:
    out_root = Path(out_root).resolve()
    now = _now_ms()
    start_ms = now - int(max(1, int(window_minutes))) * 60 * 1000

    from tools.artifact_contracts_check import build_report as build_contracts

    contracts = build_contracts(str(out_root), str(contracts_cfg))
    decision = _read_json(out_root / "decision_bundle.json")
    decision_ts = _safe_int(decision.get("ts_ms", 0), 0)
    decision_age = _age_sec(decision_ts) if decision_ts > 0 else None

    gate_last, gate_ref = _latest_production_gate_report(out_root)
    gate_ts = _safe_int((gate_last or {}).get("ts_ms", 0), 0) if isinstance(gate_last, dict) else 0
    gate_age = _age_sec(gate_ts) if gate_ts > 0 else None
    gate_fresh = bool(gate_age is not None and int(gate_age) <= int(max_gate_age_sec))

    exec_tail = _tail_jsonl(out_root / "executor_events.jsonl", max_lines=2000)
    exec_last_ts = _latest_jsonl_ts_ms(exec_tail)
    exec_last_age = _age_sec(exec_last_ts)

    risk_tail = _tail_jsonl(out_root / "risk_events.jsonl", max_lines=1000)
    risk_last_ts = _latest_jsonl_ts_ms(risk_tail)
    risk_last_age = _age_sec(risk_last_ts)

    alerts_tail = _tail_jsonl(out_root / "alerts.jsonl", max_lines=800)
    alerts_last_ts = _latest_jsonl_ts_ms(alerts_tail)
    alerts_last_age = _age_sec(alerts_last_ts)

    income_cursor = _read_json(out_root / "income_cursor.json")
    income_cursor_last_time = _safe_int(income_cursor.get("last_time_ms", 0), 0) if isinstance(income_cursor, dict) else 0
    income_cursor_updated_ts = _safe_int(income_cursor.get("updated_ts_ms", 0), 0) if isinstance(income_cursor, dict) else 0
    income_cursor_last_age = _age_sec(int(income_cursor_last_time)) if income_cursor_last_time > 0 else None
    income_cursor_updated_age = _age_sec(int(income_cursor_updated_ts)) if income_cursor_updated_ts > 0 else None
    income_tail = _tail_jsonl(out_root / "income_events.jsonl", max_lines=2000)
    income_last_time = _latest_income_time_ms(income_tail)
    income_last_age = _age_sec(int(income_last_time)) if income_last_time is not None and int(income_last_time) > 0 else None

    daily_attr = _read_json(out_root / "daily_attribution.json")
    daily_attr_ts = _safe_int(daily_attr.get("ts_ms", 0), 0) if isinstance(daily_attr, dict) else 0
    daily_attr_age = _age_sec(int(daily_attr_ts)) if daily_attr_ts > 0 else None
    daily_attr_totals = (daily_attr.get("totals", {}) if isinstance(daily_attr.get("totals", {}), dict) else {}) if isinstance(daily_attr, dict) else {}
    daily_attr_rows = _safe_int(daily_attr_totals.get("rows", 0), 0) if isinstance(daily_attr_totals, dict) else 0
    daily_attr_net = None
    try:
        daily_attr_net = float(daily_attr_totals.get("net_income", 0.0)) if isinstance(daily_attr_totals, dict) else None
    except Exception:
        daily_attr_net = None

    daily_days = _daily_summary_days(out_root / "daily_reports")
    anchor = daily_days[-1] if daily_days else datetime.datetime.utcfromtimestamp(now / 1000).strftime("%Y%m%d")
    missing_days: list[str] = []
    stub_days: list[str] = []
    try:
        anchor_dt = datetime.datetime.strptime(anchor, "%Y%m%d").date()
        for i in range(30):
            d = (anchor_dt - datetime.timedelta(days=i)).strftime("%Y%m%d")
            p = out_root / "daily_reports" / f"daily_summary_{d}.json"
            if not p.exists():
                missing_days.append(d)
                continue
            if _is_stub_daily_summary(p):
                stub_days.append(d)
    except Exception:
        missing_days = []
        stub_days = []

    issues: list[dict] = []
    suggested_actions: list[dict] = []

    if not bool(contracts.get("ok", False)):
        fails = contracts.get("failed", []) if isinstance(contracts.get("failed", []), list) else []
        issues.append({"code": "artifact_contracts_fail", "status": "NO_GO", "detail": f"failed_count={len(fails)}"})
        suggested_actions.append({"action": "FIX_MISSING_OR_STALE_ARTIFACTS", "reason": "artifact_contracts_fail"})

    if require_decision_bundle:
        if not bool(decision):
            issues.append({"code": "missing_decision_bundle", "status": "NO_GO", "detail": "decision_bundle.json missing/invalid"})
            suggested_actions.append({"action": "RUN_PHASE_E_PIPELINE_CONTROLLER", "reason": "missing_decision_bundle"})
        elif decision_age is None or int(decision_age) > int(max_events_age_sec):
            issues.append({"code": "decision_bundle_stale", "status": "NO_GO", "detail": f"age_sec={decision_age} cap={int(max_events_age_sec)}"})
            suggested_actions.append({"action": "CHECK_PIPELINE_CONTROLLER_TIMER", "reason": "decision_bundle_stale"})

    if gate_ref is None:
        issues.append({"code": "missing_production_gate_report", "status": "NO_GO", "detail": "no acceptance_runs production_gate_report"})
        suggested_actions.append({"action": "RUN_PRODUCTION_GATE", "reason": "missing_production_gate_report"})
    elif not gate_fresh:
        issues.append({"code": "production_gate_stale", "status": "NO_GO", "detail": f"age_sec={gate_age} cap={int(max_gate_age_sec)}"})
        suggested_actions.append({"action": "CHECK_PRODUCTION_GATE_TIMER", "reason": "production_gate_stale"})

    if exec_last_ts is None:
        issues.append({"code": "missing_executor_events", "status": "NO_GO", "detail": "executor_events.jsonl missing/empty"})
        suggested_actions.append({"action": "CHECK_EXECUTOR_LOOP_SERVICE", "reason": "missing_executor_events"})
    elif exec_last_age is not None and int(exec_last_age) > int(max_events_age_sec):
        issues.append({"code": "executor_events_stale", "status": "NO_GO", "detail": f"age_sec={exec_last_age} cap={int(max_events_age_sec)}"})
        suggested_actions.append({"action": "RESTART_EXECUTOR_LOOP", "reason": "executor_events_stale"})

    if risk_last_ts is not None and risk_last_age is not None and int(risk_last_age) > int(max_events_age_sec):
        issues.append({"code": "risk_events_stale", "status": "WARN", "detail": f"age_sec={risk_last_age} cap={int(max_events_age_sec)}"})

    if alerts_last_ts is not None and alerts_last_age is not None and int(alerts_last_age) > int(max_events_age_sec):
        issues.append({"code": "alerts_stale", "status": "WARN", "detail": f"age_sec={alerts_last_age} cap={int(max_events_age_sec)}"})

    income_cap = int(max(1, int(income_stale_cap_sec)))
    if (not bool(income_cursor)) or int(income_cursor_last_time) <= 0:
        issues.append({"code": "income_cursor_missing", "status": "WARN", "detail": "income_cursor.json missing/invalid or last_time_ms<=0"})
        suggested_actions.append({"action": "CHECK_INCOME_SOURCE", "reason": "income_cursor_missing"})
    elif income_cursor_last_age is not None and int(income_cursor_last_age) > int(income_cap):
        issues.append(
            {
                "code": "income_cursor_stale",
                "status": "WARN",
                "detail": f"age_sec={income_cursor_last_age} cap={int(income_cap)} last_time_ms={income_cursor_last_time}",
            }
        )
        suggested_actions.append({"action": "CHECK_INCOME_SOURCE", "reason": "income_cursor_stale"})

    if bool(daily_attr) and int(daily_attr_rows) <= 0 and (income_cursor_last_age is not None and int(income_cursor_last_age) > int(income_cap)):
        issues.append({"code": "daily_attribution_empty", "status": "WARN", "detail": "totals.rows=0 and income_cursor_stale"})
        suggested_actions.append({"action": "CHECK_DAILY_ATTRIBUTION_INPUTS", "reason": "daily_attribution_empty"})

    if missing_days:
        issues.append({"code": "daily_summary_missing_days", "status": "WARN", "detail": f"anchor={anchor} missing_30d={len(missing_days)}"})
        suggested_actions.append(make_suggested(action=SuggestedActionName.CHECK_DAILY_REPORT_TIMERS, reason="daily_summary_missing_days"))
        suggested_actions.append(
            make_suggested(action=SuggestedActionName.RUN_DAILY_REPORTS_BACKFILL_REPORT, reason="daily_summary_missing_days", detail=missing_days[:10])
        )
        suggested_actions.append(
            make_suggested(action=SuggestedActionName.RUN_DAILY_REPORTS_BACKFILL_STUB, reason="daily_summary_missing_days", detail=missing_days[:10])
        )

    if stub_days:
        issues.append({"code": "daily_summary_stub_days", "status": "WARN", "detail": f"anchor={anchor} stub_30d={len(stub_days)}"})
        suggested_actions.append(make_suggested(action=SuggestedActionName.RUN_DAILY_REPORTS_BACKFILL_REPORT, reason="daily_summary_stub_days", detail=stub_days[:10]))
        suggested_actions.append(make_suggested(action=SuggestedActionName.RUN_DAILY_REPORTS_BACKFILL_RECONSTRUCT, reason="daily_summary_stub_days", detail=stub_days[:10]))

    ok = not any(str(i.get("status", "")).upper() == "NO_GO" for i in issues)

    refs = {
        "artifact_contracts_report": str(contracts.get("cfg_path") or ""),
        "artifact_contracts_report_path": (out_root / "artifact_contracts_report.json").as_posix(),
        "decision_bundle": (out_root / "decision_bundle.json").as_posix(),
        "production_gate_report": gate_ref,
        "executor_events": (out_root / "executor_events.jsonl").as_posix(),
        "risk_events": (out_root / "risk_events.jsonl").as_posix(),
        "alerts": (out_root / "alerts.jsonl").as_posix(),
        "income_cursor": (out_root / "income_cursor.json").as_posix(),
        "income_events": (out_root / "income_events.jsonl").as_posix(),
        "daily_attribution": (out_root / "daily_attribution.json").as_posix(),
        "daily_reports_dir": (out_root / "daily_reports").as_posix(),
    }

    return {
        "schema": "phase_e_continuity_report_v1",
        "ts_ms": now,
        "output_dir": out_root.as_posix(),
        "window": {"minutes": int(window_minutes), "start_ts_ms": int(start_ms), "end_ts_ms": int(now)},
        "ok": bool(ok),
        "checks": {
            "artifact_contracts": {"ok": bool(contracts.get("ok", False)), "failed_count": len(contracts.get("failed", [])) if isinstance(contracts.get("failed", []), list) else None},
            "decision_bundle": {"present": bool(decision), "ts_ms": decision_ts or None, "age_sec": decision_age},
            "production_gate_last": {"present": bool(gate_ref), "ts_ms": gate_ts or None, "age_sec": gate_age, "max_age_sec": int(max_gate_age_sec), "fresh": bool(gate_fresh)},
            "executor_events": {"last_ts_ms": exec_last_ts, "last_age_sec": exec_last_age, "max_age_sec": int(max_events_age_sec)},
            "risk_events": {"last_ts_ms": risk_last_ts, "last_age_sec": risk_last_age, "max_age_sec": int(max_events_age_sec)},
            "alerts": {"last_ts_ms": alerts_last_ts, "last_age_sec": alerts_last_age, "max_age_sec": int(max_events_age_sec)},
            "income": {
                "cursor_present": bool(income_cursor),
                "cursor_last_time_ms": (income_cursor_last_time or None),
                "cursor_last_age_sec": income_cursor_last_age,
                "cursor_updated_ts_ms": (income_cursor_updated_ts or None),
                "cursor_updated_age_sec": income_cursor_updated_age,
                "events_last_time_ms": income_last_time,
                "events_last_age_sec": income_last_age,
                "stale_cap_sec": int(income_cap),
            },
            "daily_attribution": {
                "present": bool(daily_attr),
                "ts_ms": (daily_attr_ts or None),
                "age_sec": daily_attr_age,
                "rows": int(daily_attr_rows),
                "net_income": daily_attr_net,
            },
            "daily_reports": {
                "daily_summary_days": int(len(daily_days)),
                "anchor": anchor,
                "missing_30d": int(len(missing_days)),
                "missing_30d_sample": missing_days[:10],
                "stub_30d": int(len(stub_days)),
                "stub_30d_sample": stub_days[:10],
            },
        },
        "issues": issues,
        "suggested_actions": suggested_actions,
        "refs": refs,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--window-minutes", type=int, default=60)
    ap.add_argument("--contracts-cfg", default="configs/phase_e_artifact_contracts.json")
    ap.add_argument("--max-gate-age-sec", type=int, default=3600)
    ap.add_argument("--max-events-age-sec", type=int, default=900)
    ap.add_argument("--income-stale-cap-sec", type=int, default=3 * 24 * 3600)
    ap.add_argument("--require-decision-bundle", type=int, default=1)
    ap.add_argument("--min-alert-interval-sec", type=int, default=1800)
    ap.add_argument("--write-alert", action="store_true")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "/var/lib/quant-sosofl/phase_e_current"
    out_root = Path(output_dir).resolve()

    rep = build_continuity_report(
        out_root,
        window_minutes=int(args.window_minutes),
        contracts_cfg=str(args.contracts_cfg),
        max_gate_age_sec=int(args.max_gate_age_sec),
        max_events_age_sec=int(args.max_events_age_sec),
        income_stale_cap_sec=int(args.income_stale_cap_sec),
        require_decision_bundle=bool(int(args.require_decision_bundle)),
    )

    out_json = out_root / "phase_e_continuity_report.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if bool(args.write_alert) and not bool(rep.get("ok", False)):
        sig = _event_sig(rep.get("issues", []) if isinstance(rep.get("issues", []), list) else [])
        state_path = out_root / "phase_e_continuity_state.json"
        if _should_emit_alerts(state_path, sig, min_interval_sec=int(args.min_alert_interval_sec)):
            payload = {
                "ts_ms": _now_ms(),
                "kind": "phase_e_continuity",
                "severity": "CRITICAL",
                "status": "NO_GO",
                "issues": rep.get("issues", []),
                "suggested_actions": rep.get("suggested_actions", []),
                "report": out_json.as_posix(),
            }
            with (out_root / "alerts.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")

    print(json.dumps({"ok": True, "report": out_json.as_posix(), "continuity_ok": bool(rep.get("ok", False))}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
