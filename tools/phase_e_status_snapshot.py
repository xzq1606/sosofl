from __future__ import annotations

import argparse
import json
import os
import time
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


def _tail_lines(path: Path, max_lines: int) -> list[str]:
    if not path.exists():
        return []
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            max_bytes = 2 * 1024 * 1024
            start = max(0, int(size) - int(max_bytes))
            f.seek(start, 0)
            b = f.read()
        text = b.decode("utf-8", errors="ignore")
        lines = text.splitlines()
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


def _age_sec(ts_ms: int | None) -> int | None:
    if not ts_ms:
        return None
    try:
        ts = int(ts_ms)
    except Exception:
        return None
    if ts <= 0:
        return None
    return int(max(0, (_now_ms() - ts) // 1000))


def _count_events(executor_events: list[dict], start_ms: int) -> dict:
    orders = 0
    order_errors = 0
    last_order_kind = None
    last_order_ts = None
    for ev in executor_events:
        ts = ev.get("ts_ms")
        try:
            ts = int(float(ts or 0))
        except Exception:
            ts = 0
        if ts <= 0 or ts < start_ms:
            continue
        kind = str(ev.get("kind", "") or "")
        if "ORDER" in kind:
            orders += 1
            if last_order_ts is None or ts >= int(last_order_ts):
                last_order_ts = int(ts)
                last_order_kind = kind
        if "ERROR" in kind and ("ORDER" in kind or "EXEC" in kind):
            order_errors += 1
    return {
        "orders_count": int(orders),
        "order_errors_count": int(order_errors),
        "last_order_kind": last_order_kind,
        "last_order_ts_ms": last_order_ts,
        "last_order_age_sec": _age_sec(last_order_ts),
    }


def _risk_summary(risk_events: list[dict], start_ms: int) -> dict:
    halt = 0
    only_reduce = 0
    last_mode = None
    last_ts = None
    for ev in risk_events:
        ts = ev.get("ts_ms")
        try:
            ts = int(float(ts or 0))
        except Exception:
            ts = 0
        if ts <= 0:
            continue
        if last_ts is None or ts >= int(last_ts):
            last_ts = int(ts)
            last_mode = str(ev.get("new_mode", "") or "").upper()
        if ts < start_ms:
            continue
        mode = str(ev.get("new_mode", "") or "").upper()
        if mode == "HALT":
            halt += 1
        if mode == "ONLY_REDUCE":
            only_reduce += 1
    return {
        "halt_count": int(halt),
        "only_reduce_count": int(only_reduce),
        "last_mode": last_mode,
        "last_mode_ts_ms": last_ts,
        "last_mode_age_sec": _age_sec(last_ts),
    }


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default


def _read_env_kv(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return {}
    out: dict[str, str] = {}
    for ln in lines:
        s = (ln or "").strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        out[str(k).strip()] = str(v).strip()
    return out


def _read_risk_policy_limits(path: str) -> dict:
    p = str(path or "").strip()
    if not p:
        return {}
    full = Path(p)
    if not full.is_absolute():
        try:
            full = Path(__file__).resolve().parents[1] / p
        except Exception:
            full = Path(p)
    if not full.exists():
        return {}
    try:
        obj = json.loads(full.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return {}
    if not isinstance(obj, dict):
        return {}
    lim = obj.get("limits", {}) if isinstance(obj.get("limits", {}), dict) else {}
    return lim if isinstance(lim, dict) else {}


def _latest_gate_report(out_root: Path) -> dict | None:
    state = _read_json(out_root / "acceptance_state.json") or {}
    run_id = str(state.get("current_run_id", "") or "").strip()
    if run_id:
        rep = _read_json(out_root / "acceptance_runs" / run_id / "production_gate_report.json")
        if isinstance(rep, dict) and rep:
            rep["_run_id"] = run_id
            return rep
    base = out_root / "acceptance_runs"
    if not base.exists() or not base.is_dir():
        return None
    runs = sorted([p for p in base.iterdir() if p.is_dir()], key=lambda x: x.name, reverse=True)
    for r in runs[:40]:
        rep = _read_json(r / "production_gate_report.json")
        if isinstance(rep, dict) and rep:
            rep["_run_id"] = r.name
            return rep
    return None


def _compute_notional_trend(pnl_rows: list[dict], start_ms: int, max_total_notional: float | None) -> dict | None:
    samples: list[tuple[int, float, int]] = []
    for r in pnl_rows or []:
        if not isinstance(r, dict):
            continue
        ts = r.get("ts_ms")
        try:
            ts = int(float(ts or 0))
        except Exception:
            ts = 0
        if ts <= 0 or ts < start_ms:
            continue
        acct = r.get("account", {})
        if not isinstance(acct, dict):
            continue
        notional = _to_float(acct.get("total_notional", 0.0), 0.0)
        positions = 0
        try:
            positions = int(float(acct.get("positions_count", 0) or 0))
        except Exception:
            positions = 0
        samples.append((ts, float(notional), int(positions)))

    if len(samples) < 2:
        return None
    samples.sort(key=lambda x: x[0])
    t0, n0, p0 = samples[0]
    t1, n1, p1 = samples[-1]
    dt_sec = max(1.0, float(t1 - t0) / 1000.0)
    dn = float(n1 - n0)
    slope_per_min = float(dn / dt_sec * 60.0)
    pct = None
    if max_total_notional is not None and float(max_total_notional) > 0:
        pct = float(n1 / float(max_total_notional) * 100.0)
    return {
        "start_ts_ms": int(t0),
        "end_ts_ms": int(t1),
        "window_sec": float(dt_sec),
        "start_total_notional": float(n0),
        "end_total_notional": float(n1),
        "delta_total_notional": float(dn),
        "slope_notional_per_min": float(slope_per_min),
        "start_positions_count": int(p0),
        "end_positions_count": int(p1),
        "max_total_notional": float(max_total_notional) if max_total_notional is not None else None,
        "end_notional_pct_of_max": float(pct) if pct is not None else None,
    }


def _parse_snapshot_ts_ms(name: str) -> int | None:
    s = str(name or "").strip()
    if not s.startswith("status_snapshot_") or not s.endswith(".json"):
        return None
    core = s[len("status_snapshot_") : -len(".json")]
    try:
        ts = int(core)
    except Exception:
        return None
    return ts if ts > 0 else None


def _prune_snapshots_dir(snap_dir: Path, *, keep_max: int, keep_days: int) -> dict:
    try:
        keep_max_i = int(keep_max)
    except Exception:
        keep_max_i = 0
    try:
        keep_days_i = int(keep_days)
    except Exception:
        keep_days_i = 0

    keep_max_i = max(0, keep_max_i)
    keep_days_i = max(0, keep_days_i)
    if keep_max_i <= 0 and keep_days_i <= 0:
        return {"deleted": 0, "kept": 0, "scanned": 0, "errors": 0}
    if not snap_dir.exists() or not snap_dir.is_dir():
        return {"deleted": 0, "kept": 0, "scanned": 0, "errors": 0}

    now_ms = _now_ms()
    entries: list[tuple[int, Path]] = []
    scanned = 0
    errors = 0
    for p in snap_dir.iterdir():
        if not p.is_file():
            continue
        ts = _parse_snapshot_ts_ms(p.name)
        if ts is None:
            continue
        scanned += 1
        entries.append((int(ts), p))

    entries.sort(key=lambda x: x[0], reverse=True)
    keep_set: set[Path] = set()
    if keep_max_i > 0:
        for _, p in entries[:keep_max_i]:
            keep_set.add(p)
    if keep_days_i > 0:
        cutoff = now_ms - int(keep_days_i) * 24 * 3600 * 1000
        for ts, p in entries:
            if int(ts) >= int(cutoff):
                keep_set.add(p)
            else:
                break

    deleted = 0
    for _, p in entries:
        if p in keep_set:
            continue
        try:
            p.unlink(missing_ok=True)
            deleted += 1
        except Exception:
            errors += 1

    return {"deleted": int(deleted), "kept": int(len(keep_set)), "scanned": int(scanned), "errors": int(errors)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--window-minutes", type=int, default=60)
    ap.add_argument("--env-path", default="/etc/quant-sosofl/env.phase_e")
    ap.add_argument("--write-file", action="store_true")
    ap.add_argument("--keep-snapshots-max", type=int, default=4000)
    ap.add_argument("--keep-snapshots-days", type=int, default=30)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    out_root = Path(output_dir)

    window_ms = int(max(1, int(args.window_minutes))) * 60 * 1000
    start_ms = _now_ms() - window_ms

    health = _read_json(out_root / "healthcheck.json") or {}
    oms = _read_json(out_root / "oms_state.json") or {}
    ops_state = _read_json(out_root / "ops_state.json") or {}
    pnl_tail = _tail_jsonl(out_root / "live_pnl_snapshot.jsonl", max_lines=1200)
    pnl_last = pnl_tail[-1] if pnl_tail else None
    env_kv = _read_env_kv(Path(str(args.env_path)))
    max_total_notional = None
    if "MAX_TOTAL_NOTIONAL" in env_kv:
        try:
            max_total_notional = float(env_kv.get("MAX_TOTAL_NOTIONAL") or 0.0)
        except Exception:
            max_total_notional = None
    risk_policy_path = str(env_kv.get("RISK_POLICY_PATH", "") or "").strip()
    risk_limits = _read_risk_policy_limits(risk_policy_path) if risk_policy_path else {}
    if (max_total_notional is None or float(max_total_notional) <= 0.0) and isinstance(risk_limits, dict):
        try:
            max_total_notional = float(risk_limits.get("max_total_notional", 0.0) or 0.0)
        except Exception:
            max_total_notional = None
    notional_trend = _compute_notional_trend(pnl_tail, start_ms=start_ms, max_total_notional=max_total_notional)

    alerts = _tail_jsonl(out_root / "alerts.jsonl", max_lines=2000)
    critical_recent = 0
    last_alert = None
    last_alert_ts = None
    for a in alerts:
        ts = a.get("ts_ms")
        try:
            ts = int(float(ts or 0))
        except Exception:
            ts = 0
        if ts > 0 and (last_alert_ts is None or ts >= int(last_alert_ts)):
            last_alert_ts = int(ts)
            last_alert = a
        if ts <= 0 or ts < start_ms:
            continue
        sev = str(a.get("severity", "") or "").upper()
        if sev in {"CRITICAL", "P0"}:
            critical_recent += 1

    exec_events = _tail_jsonl(out_root / "executor_events.jsonl", max_lines=4000)
    exec_summary = _count_events(exec_events, start_ms=start_ms)

    risk_events = _tail_jsonl(out_root / "risk_events.jsonl", max_lines=2000)
    risk_summary = _risk_summary(risk_events, start_ms=start_ms)
    gate_last = _latest_gate_report(out_root)
    gate_age_sec = _age_sec(gate_last.get("ts_ms")) if isinstance(gate_last, dict) else None
    max_gate_age_sec = int(max(300, int(window_ms // 1000)))
    soak_summary = _read_json(out_root / "soak_summary.json")
    execq_redline = _read_json(out_root / "exec_quality_redline_report.json")
    cost_redline = _read_json(out_root / "cost_deviation_redline_report.json")
    contracts = _read_json(out_root / "artifact_contracts_report.json")

    snapshot = {
        "ok": True,
        "ts_ms": _now_ms(),
        "window_minutes": int(args.window_minutes),
        "health": {
            "ts_ms": health.get("ts_ms"),
            "age_sec": _age_sec(health.get("ts_ms")),
            "mode": health.get("mode"),
            "pause_entries": health.get("pause_entries"),
            "severity": health.get("severity"),
        },
        "oms": {
            "ts_ms": oms.get("ts_ms"),
            "age_sec": _age_sec(oms.get("ts_ms")),
            "risk_mode": oms.get("risk_mode"),
            "pause_entries": oms.get("pause_entries"),
            "positions_count": oms.get("positions_count"),
        },
        "ops_pause": {
            "ts_ms": ops_state.get("ts_ms"),
            "age_sec": _age_sec(ops_state.get("ts_ms")),
            "pause_entries": ops_state.get("pause_entries"),
        },
        "pnl_last": {
            "ts_ms": pnl_last.get("ts_ms") if isinstance(pnl_last, dict) else None,
            "age_sec": _age_sec(pnl_last.get("ts_ms")) if isinstance(pnl_last, dict) else None,
            "account": (pnl_last.get("account") if isinstance(pnl_last, dict) else None),
            "income_24h": (pnl_last.get("income_24h") if isinstance(pnl_last, dict) else None),
            "today_income": (pnl_last.get("today_income") if isinstance(pnl_last, dict) else None),
        },
        "notional_trend": notional_trend,
        "alerts": {
            "critical_recent": int(critical_recent),
            "last": {
                "ts_ms": last_alert_ts,
                "age_sec": _age_sec(last_alert_ts),
                "severity": last_alert.get("severity") if isinstance(last_alert, dict) else None,
                "kind": last_alert.get("kind") if isinstance(last_alert, dict) else None,
                "status": last_alert.get("status") if isinstance(last_alert, dict) else None,
                "note": last_alert.get("note") if isinstance(last_alert, dict) else None,
            }
            if isinstance(last_alert, dict)
            else None,
        },
        "execution": exec_summary,
        "risk_events": risk_summary,
        "soak_summary": {
            "status": (soak_summary.get("status") if isinstance(soak_summary, dict) else None),
            "reasons": (soak_summary.get("reasons") if isinstance(soak_summary, dict) else None),
            "risk": (soak_summary.get("risk") if isinstance(soak_summary, dict) else None),
            "window": (soak_summary.get("window") if isinstance(soak_summary, dict) else None),
        }
        if isinstance(soak_summary, dict)
        else None,
        "production_gate_last": {
            "run_id": (gate_last.get("_run_id") if isinstance(gate_last, dict) else None),
            "ts_ms": (gate_last.get("ts_ms") if isinstance(gate_last, dict) else None),
            "age_sec": gate_age_sec,
            "max_age_sec": max_gate_age_sec,
            "fresh": (gate_age_sec is not None and gate_age_sec <= max_gate_age_sec),
            "ok": (gate_last.get("ok") if isinstance(gate_last, dict) else None),
            "profile": (gate_last.get("profile") if isinstance(gate_last, dict) else None),
            "failed": (gate_last.get("failed") if isinstance(gate_last, dict) else None),
        }
        if isinstance(gate_last, dict)
        else None,
        "env": {
            "MAX_TOTAL_NOTIONAL": max_total_notional,
            "RISK_POLICY_PATH": risk_policy_path or None,
        },
        "risk_limits": {
            "present": bool(risk_limits),
            "max_total_notional": (risk_limits.get("max_total_notional") if isinstance(risk_limits, dict) else None),
            "max_positions_count": (risk_limits.get("max_positions_count") if isinstance(risk_limits, dict) else None),
            "max_unrealized_loss_abs": (risk_limits.get("max_unrealized_loss_abs") if isinstance(risk_limits, dict) else None),
            "max_daily_loss_abs": (risk_limits.get("max_daily_loss_abs") if isinstance(risk_limits, dict) else None),
        },
        "exec_quality_redline": {
            "present": bool(execq_redline),
            "ts_ms": execq_redline.get("ts_ms") if isinstance(execq_redline, dict) else None,
            "age_sec": _age_sec(execq_redline.get("ts_ms")) if isinstance(execq_redline, dict) else None,
            "ok": execq_redline.get("ok") if isinstance(execq_redline, dict) else None,
            "failed": execq_redline.get("failed") if isinstance(execq_redline, dict) else None,
            "timeout_rate_p90": (((execq_redline.get("stats") or {}).get("timeout_order_rate") or {}).get("p90")) if isinstance(execq_redline, dict) else None,
            "order_error_rate_p90": (((execq_redline.get("stats") or {}).get("order_error_rate") or {}).get("p90")) if isinstance(execq_redline, dict) else None,
        },
        "cost_deviation_redline": {
            "present": bool(cost_redline),
            "ts_ms": cost_redline.get("ts_ms") if isinstance(cost_redline, dict) else None,
            "age_sec": _age_sec(cost_redline.get("ts_ms")) if isinstance(cost_redline, dict) else None,
            "ok": cost_redline.get("ok") if isinstance(cost_redline, dict) else None,
            "failed": cost_redline.get("failed") if isinstance(cost_redline, dict) else None,
            "total_cost_bps_p90": (((cost_redline.get("stats") or {}).get("total_cost_bps") or {}).get("p90")) if isinstance(cost_redline, dict) else None,
        },
        "artifact_contracts": {
            "present": bool(contracts),
            "ts_ms": contracts.get("ts_ms") if isinstance(contracts, dict) else None,
            "age_sec": _age_sec(contracts.get("ts_ms")) if isinstance(contracts, dict) else None,
            "ok": contracts.get("ok") if isinstance(contracts, dict) else None,
            "failed_count": len(contracts.get("failed", [])) if isinstance(contracts, dict) and isinstance(contracts.get("failed", []), list) else None,
        },
    }

    if bool(args.write_file):
        ts_ms = int(_now_ms())
        p = out_root / "snapshots" / f"status_snapshot_{ts_ms}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        snapshot["written_to"] = p.as_posix()
        p_latest = out_root / "snapshots" / "status_snapshot_latest.json"
        p_latest.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        p_root = out_root / "status_snapshot.json"
        p_root.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        prune = _prune_snapshots_dir(p.parent, keep_max=int(args.keep_snapshots_max), keep_days=int(args.keep_snapshots_days))
        snapshot["snapshots_retention"] = prune

    print(json.dumps(snapshot, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
