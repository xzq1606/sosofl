from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _to_int(x) -> int | None:
    if x is None:
        return None
    try:
        return int(x)
    except Exception:
        return None


def _to_float(x) -> float | None:
    if x is None:
        return None
    try:
        return float(x)
    except Exception:
        return None


def _p(path: Path) -> str:
    try:
        return str(path.resolve()).replace("\\", "/")
    except Exception:
        return str(path).replace("\\", "/")


def _read_json(path: Path) -> dict | None:
    if not path.exists() or not path.is_file():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _read_jsonl_tail(path: Path, max_bytes: int = 512 * 1024) -> list[dict]:
    if not path.exists() or not path.is_file():
        return []
    try:
        size = int(path.stat().st_size or 0)
    except Exception:
        size = 0
    start = 0
    if size > max_bytes:
        start = max(0, size - max_bytes)
    try:
        with path.open("rb") as f:
            if start:
                f.seek(start)
            b = f.read(size - start if size > start else max_bytes)
    except Exception:
        return []
    try:
        text = b.decode("utf-8")
    except Exception:
        text = b.decode("utf-8", errors="replace")
    rows: list[dict] = []
    for ln in text.splitlines():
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


def _latest_jsonl_obj(path: Path) -> dict | None:
    rows = _read_jsonl_tail(path)
    last = None
    last_ts = None
    for r in rows:
        ts = _to_int(r.get("ts_ms", None))
        if ts is None:
            continue
        if last_ts is None or ts >= last_ts:
            last_ts = ts
            last = r
    return last if isinstance(last, dict) else None


def _pick_gate_report_path(output_dir: Path) -> str:
    st = _read_json(output_dir / "acceptance_state.json") or {}
    rid = str(st.get("current_run_id", "") or "").strip()
    if rid:
        return _p(output_dir / "acceptance_runs" / rid / "production_gate_report.json")
    return ""


def _fresh_enough(ts_ms: int | None, *, now_ms: int, window_ms: int) -> bool:
    if ts_ms is None or ts_ms <= 0:
        return False
    return (now_ms - int(ts_ms)) <= int(window_ms)


def _income_brief(income: dict | None) -> dict | None:
    if not isinstance(income, dict):
        return None
    return {
        "net_income": _to_float(income.get("net_income", None)),
        "funding": _to_float(income.get("funding", None)),
        "fees": _to_float(income.get("fees", None)),
        "realized_pnl": _to_float(income.get("realized_pnl", None)),
    }


def _account_brief(account: dict | None) -> dict | None:
    if not isinstance(account, dict):
        return None
    return {
        "positions_count": _to_int(account.get("positions_count", None)),
        "total_notional": _to_float(account.get("total_notional", None)),
        "total_unrealized_pnl": _to_float(account.get("total_unrealized_pnl", None)),
    }


def _has_real_activity(snap: dict | None) -> bool:
    if not isinstance(snap, dict):
        return False
    today = snap.get("today_income", None)
    inc24 = snap.get("income_24h", None)
    for inc in (today, inc24):
        b = _income_brief(inc)
        if not b:
            continue
        fees = b.get("fees", None)
        realized = b.get("realized_pnl", None)
        funding = b.get("funding", None)
        net = b.get("net_income", None)
        if fees is not None and abs(float(fees)) > 0:
            return True
        if realized is not None and abs(float(realized)) > 0:
            return True
        if funding is not None and abs(float(funding)) > 0:
            return True
        if net is not None and abs(float(net)) > 0:
            return True
    acc = _account_brief(snap.get("account", None))
    if acc and (acc.get("positions_count") or 0) > 0:
        return True
    return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oneclick_day0")
    ap.add_argument("--output-dir", default="", help="覆盖 OUTPUT_DIR（默认读取环境变量）")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    ap.add_argument("--window-hours", type=float, default=6.0)
    args = ap.parse_args(argv)

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    output_dir = Path(out)
    now_ms = _now_ms()
    window_ms = int(float(args.window_hours) * 3600 * 1000)

    health = _read_json(output_dir / "healthcheck.json") or {}
    health_ts = _to_int(health.get("ts_ms", None))
    pause_entries = bool(health.get("pause_entries", False)) if isinstance(health, dict) else False

    exec_plan = _read_json(output_dir / "execute_plan_result.json") or {}
    dry_run = bool(exec_plan.get("dry_run", False)) if isinstance(exec_plan, dict) else None

    decision_bundle_path = output_dir / "decision_bundle.json"
    decision_bundle = _read_json(decision_bundle_path) or {}
    decision_ts_ms = _to_int(decision_bundle.get("ts_ms", None))
    if decision_ts_ms is None and decision_bundle_path.exists():
        try:
            decision_ts_ms = int(decision_bundle_path.stat().st_mtime * 1000)
        except Exception:
            decision_ts_ms = None

    gate_report_path = _pick_gate_report_path(output_dir)
    pnl_path = output_dir / "live_pnl_snapshot.jsonl"
    pnl_last = _latest_jsonl_obj(pnl_path)
    pnl_ts = _to_int((pnl_last or {}).get("ts_ms", None)) if isinstance(pnl_last, dict) else None
    pnl_mode = str((pnl_last or {}).get("mode", "") or "").strip().upper() if isinstance(pnl_last, dict) else ""

    executor_path = output_dir / "executor_events.jsonl"
    executor_last = _latest_jsonl_obj(executor_path)
    executor_ts = _to_int((executor_last or {}).get("ts_ms", None)) if isinstance(executor_last, dict) else None

    recon_path = output_dir / "reconciliation_report.jsonl"
    recon_last = _latest_jsonl_obj(recon_path)
    recon_ok = (bool(recon_last.get("ok")) if isinstance(recon_last, dict) and "ok" in recon_last else None)
    recon_sev = (str(recon_last.get("severity", "") or "").strip().upper() or None) if isinstance(recon_last, dict) else None

    blockers: list[str] = []
    if not _fresh_enough(health_ts, now_ms=now_ms, window_ms=window_ms):
        blockers.append("healthcheck_stale_or_missing")
    if dry_run is True:
        blockers.append("execute_plan_dry_run_true")
    if not _fresh_enough(executor_ts, now_ms=now_ms, window_ms=window_ms):
        blockers.append("executor_events_stale_or_missing")
    if not _fresh_enough(pnl_ts, now_ms=now_ms, window_ms=window_ms):
        blockers.append("live_pnl_snapshot_stale_or_missing")
    if pnl_mode and pnl_mode in {"DRY_RUN", "DRYRUN"}:
        blockers.append("pnl_mode_is_dry_run")
    if not _has_real_activity(pnl_last):
        blockers.append("no_real_activity_detected")
    if recon_ok is False or (recon_sev in {"CRITICAL", "FAIL"}):
        blockers.append("reconciliation_not_ok")

    ready = len(blockers) == 0
    status = "DAY0_READY" if ready else "DAY0_NOT_READY"
    evidence = {
        "conclude_path": _p(decision_bundle_path) if decision_bundle_path.exists() else "",
        "conclude_ts_ms": decision_ts_ms,
        "gate_report_path": gate_report_path,
        "health_path": _p(output_dir / "healthcheck.json") if (output_dir / "healthcheck.json").exists() else "",
        "health_ts_ms": health_ts,
        "pnl_path": _p(pnl_path) if pnl_path.exists() else "",
        "pnl_ts_ms": pnl_ts,
        "executor_events_path": _p(executor_path) if executor_path.exists() else "",
        "executor_events_ts_ms": executor_ts,
        "reconciliation_report_path": _p(recon_path) if recon_path.exists() else "",
    }
    payload = {
        "schema": "oneclick_day0_v1",
        "ts_ms": now_ms,
        "status": status,
        "ready": bool(ready),
        "blockers": blockers,
        "facts": {
            "pause_entries": bool(pause_entries),
            "execute_plan_dry_run": dry_run,
            "reconciliation_ok": recon_ok,
            "reconciliation_severity": recon_sev,
            "pnl_mode": pnl_mode or None,
            "pnl_today_income": _income_brief((pnl_last or {}).get("today_income", None) if isinstance(pnl_last, dict) else None),
            "pnl_income_24h": _income_brief((pnl_last or {}).get("income_24h", None) if isinstance(pnl_last, dict) else None),
            "account": _account_brief((pnl_last or {}).get("account", None) if isinstance(pnl_last, dict) else None),
        },
        "evidence": evidence,
    }

    if str(args.format) == "json":
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0 if ready else 2

    sys.stdout.write(f"{status} ready={str(bool(ready)).lower()} blockers={','.join(blockers) if blockers else 'none'}\n")
    sys.stdout.write(
        f"EVIDENCE conclude={evidence.get('conclude_path')} ts_ms={evidence.get('conclude_ts_ms')} gate_report={evidence.get('gate_report_path')}\n"
    )
    return 0 if ready else 2


if __name__ == "__main__":
    raise SystemExit(main())
