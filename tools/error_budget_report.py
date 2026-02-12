from __future__ import annotations

import argparse
import json
import os
import time
from collections import Counter
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _safe_int(x: object, default: int = 0) -> int:
    try:
        return int(float(x)) if isinstance(x, (int, float)) else int(str(x).strip())
    except Exception:
        return int(default)


def _safe_float(x: object, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(_read_text(path))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _read_jsonl(path: Path, limit: int = 200000) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = _read_text(path).splitlines()
    except Exception:
        return []
    if len(lines) > limit:
        lines = lines[-limit:]
    out: list[dict] = []
    for ln in lines:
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
            out.append(obj)
    return out


def _window_cutoff_ms(hours: float) -> int:
    return _now_ms() - int(float(hours) * 3600.0 * 1000.0)


def _gate_ok_rate(out_dir: Path, *, cutoff_ms: int, lookback_runs: int) -> dict:
    base = out_dir / "acceptance_runs"
    if not base.exists():
        return {"ok_rate": None, "runs": 0, "ok": 0, "recent": []}
    dirs = sorted([p for p in base.iterdir() if p.is_dir()], key=lambda x: x.name, reverse=True)
    ok = 0
    runs = 0
    recent: list[dict] = []
    for d in dirs:
        rep = _read_json(d / "production_gate_report.json")
        if not isinstance(rep, dict) or not rep:
            continue
        ts_ms = _safe_int(rep.get("ts_ms", 0), 0)
        if ts_ms and ts_ms < int(cutoff_ms):
            continue
        runs += 1
        passed = bool(rep.get("ok", False)) and not (isinstance(rep.get("failed", []), list) and rep.get("failed", []))
        if passed:
            ok += 1
        recent.append(
            {
                "run_id": d.name,
                "ts_ms": ts_ms or None,
                "ok": bool(passed),
                "profile": rep.get("profile", None),
                "failed": rep.get("failed", None),
            }
        )
        if runs >= int(lookback_runs):
            break
    ok_rate = (float(ok) / float(runs)) if runs > 0 else None
    return {"ok_rate": ok_rate, "runs": int(runs), "ok": int(ok), "recent": recent}


def _risk_counts(out_dir: Path, *, cutoff_ms: int, ignore_substrings: list[str], ignore_exact: list[str]) -> dict:
    rows = _read_jsonl(out_dir / "risk_events.jsonl", limit=200000)
    only_reduce_raw: list[dict] = []
    halt: list[dict] = []
    for r in rows:
        ts_ms = _safe_int(r.get("ts_ms", 0), 0)
        if ts_ms < int(cutoff_ms):
            continue
        mode = str(r.get("new_mode", "") or "").upper()
        if mode == "ONLY_REDUCE":
            only_reduce_raw.append(r)
        elif mode == "HALT":
            halt.append(r)
    subs = [str(s).upper() for s in (ignore_substrings or []) if str(s).strip()]
    exc = [str(s) for s in (ignore_exact or []) if str(s).strip()]
    only_reduce_eff: list[dict] = []
    for r in only_reduce_raw:
        reason = str(r.get("reason", "") or "")
        up = reason.upper()
        if reason in exc:
            continue
        if subs and any(s in up for s in subs):
            continue
        only_reduce_eff.append(r)
    reasons = Counter([str(r.get("reason", "") or "") for r in only_reduce_eff])
    return {
        "only_reduce_events_raw": int(len(only_reduce_raw)),
        "only_reduce_events": int(len(only_reduce_eff)),
        "halt_events": int(len(halt)),
        "top_only_reduce_reasons": dict(reasons.most_common(20)),
        "ignore_only_reduce_reason_substrings": subs,
        "ignore_only_reduce_reasons_exact": exc,
    }


def _exec_counts(out_dir: Path, *, cutoff_ms: int) -> dict:
    rows = _read_jsonl(out_dir / "executor_events.jsonl", limit=200000)
    order_error = 0
    final_state = 0
    final_state_timeout = 0
    cancel_timeout = 0
    for r in rows:
        ts_ms = _safe_int(r.get("ts_ms", 0), 0)
        if ts_ms < int(cutoff_ms):
            continue
        k = str(r.get("kind", "") or "").strip()
        if k == "ORDER_ERROR":
            order_error += 1
        elif k == "ORDER_FINAL_STATE":
            final_state += 1
            if bool(r.get("timed_out", False)):
                final_state_timeout += 1
        elif k == "ORDER_CANCEL_TIMEOUT":
            cancel_timeout += 1
    denom = max(0, int(final_state))
    order_error_rate = (float(order_error) / float(denom)) if denom > 0 else 0.0
    timeout_order_rate = (float(final_state_timeout) / float(denom)) if denom > 0 else 0.0
    return {
        "order_error_count": int(order_error),
        "order_final_state_count": int(final_state),
        "timeout_order_count": int(final_state_timeout),
        "timeout_order_rate": float(timeout_order_rate),
        "order_error_rate": float(order_error_rate),
        "order_cancel_timeout_count": int(cancel_timeout),
    }


def _cfg_get(cfg: dict, key: str, default):
    v = cfg.get(key, default)
    return v if v is not None else default


def _normalize_cfg(cfg: dict) -> dict:
    burn_windows = cfg.get("burn_windows_hours", None)
    if not isinstance(burn_windows, list) or not burn_windows:
        burn_windows = [1.0, 6.0, float(_cfg_get(cfg, "window_hours", 24.0))]
    burn_windows_f = []
    for x in burn_windows:
        h = _safe_float(x, 0.0)
        if h > 0:
            burn_windows_f.append(float(h))
    burn_windows_f = sorted(list(set(burn_windows_f)))
    if not burn_windows_f:
        burn_windows_f = [24.0]

    gate = cfg.get("gate", {}) if isinstance(cfg.get("gate", {}), dict) else {}
    risk = cfg.get("risk", {}) if isinstance(cfg.get("risk", {}), dict) else {}
    ex = cfg.get("exec", {}) if isinstance(cfg.get("exec", {}), dict) else {}
    red = cfg.get("redlines", {}) if isinstance(cfg.get("redlines", {}), dict) else {}

    return {
        "version": int(_safe_int(cfg.get("version", 1), 1)),
        "burn_windows_hours": burn_windows_f,
        "gate": {
            "runs_lookback": int(_safe_int(gate.get("runs_lookback", cfg.get("gate_runs_lookback", 12)), 12)),
            "ok_rate_min": float(_safe_float(gate.get("ok_rate_min", cfg.get("gate_ok_rate_min", 0.9)), 0.9)),
        },
        "risk": {
            "max_real_only_reduce_events": int(_safe_int(risk.get("max_real_only_reduce_events", cfg.get("max_real_only_reduce_events", 0)), 0)),
            "max_halt_events": int(_safe_int(risk.get("max_halt_events", cfg.get("max_halt_events", 0)), 0)),
            "ignore_only_reduce_reason_substrings": risk.get(
                "ignore_only_reduce_reason_substrings", cfg.get("ignore_only_reduce_reason_substrings", ["FORCED"])
            )
            or ["FORCED"],
            "ignore_only_reduce_reasons_exact": risk.get("ignore_only_reduce_reasons_exact", cfg.get("ignore_only_reduce_reasons_exact", [])) or [],
        },
        "exec": {
            "min_order_final_state_count": int(_safe_int(ex.get("min_order_final_state_count", 0), 0)),
            "max_order_error_rate": float(_safe_float(ex.get("max_order_error_rate", 1.0), 1.0)),
            "max_timeout_order_rate": float(_safe_float(ex.get("max_timeout_order_rate", 1.0), 1.0)),
        },
        "redlines": {
            "enabled": bool(red.get("enabled", False)),
            "max_age_sec": int(_safe_int(red.get("max_age_sec", 2 * 24 * 3600), 2 * 24 * 3600)),
            "require_exec_quality_ok": bool(red.get("require_exec_quality_ok", True)),
            "require_cost_deviation_ok": bool(red.get("require_cost_deviation_ok", True)),
            "allow_missing": bool(red.get("allow_missing", False)),
            "exec_quality_path": str(red.get("exec_quality_path", "exec_quality_redline_report.json") or "exec_quality_redline_report.json"),
            "cost_deviation_path": str(red.get("cost_deviation_path", "cost_deviation_redline_report.json") or "cost_deviation_redline_report.json"),
        },
    }

def _age_sec(ts_ms: object) -> float | None:
    ts = _safe_int(ts_ms, 0)
    if ts <= 0:
        return None
    return float(_now_ms() - ts) / 1000.0


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _resolve_cfg_path(p: str) -> Path:
    s = str(p or "").strip()
    if not s:
        return Path("")
    pp = Path(s)
    if pp.is_absolute():
        return pp
    return _repo_root() / pp


def _extract_max_total_notional_from_policy(out_dir: Path) -> float | None:
    health = _read_json(out_dir / "healthcheck.json") or {}
    if not isinstance(health, dict):
        health = {}
    policy_path = str(health.get("policy_path", "") or "").strip()
    if not policy_path:
        return None
    p = _resolve_cfg_path(policy_path)
    obj = _read_json(p) or {}
    limits = obj.get("limits", {}) if isinstance(obj.get("limits", {}), dict) else {}
    try:
        v = float(limits.get("max_total_notional", 0) or 0)
        return v if v > 0 else None
    except Exception:
        return None


def _short_overlay_eval(out_dir: Path, cfg_raw: dict) -> tuple[bool, list[str], dict]:
    ov = cfg_raw.get("short_overlay", {}) if isinstance(cfg_raw.get("short_overlay", {}), dict) else {}
    if not bool(ov.get("enabled", False)):
        return True, [], {"enabled": False}

    reasons: list[str] = []
    ok = True
    now_ms = _now_ms()

    cap = _extract_max_total_notional_from_policy(out_dir)
    daily = _read_json(out_dir / "daily_status.json") or {}
    attr = daily.get("attribution", {}) if isinstance(daily.get("attribution", {}), dict) else {}
    funding = _safe_float(attr.get("funding", 0.0), 0.0)
    funding_loss = max(0.0, -float(funding))
    funding_loss_bps = None
    if cap and cap > 0:
        funding_loss_bps = float(funding_loss / float(cap) * 10000.0)

    cost = _read_json(out_dir / "cost_deviation_report.json") or {}
    observed = cost.get("observed", {}) if isinstance(cost.get("observed", {}), dict) else {}
    fee_bps = observed.get("fee_bps", None)
    slip_p90 = observed.get("adverse_slippage_bps_p90", None)
    total_cost_bps_p90 = None
    try:
        if fee_bps is not None and slip_p90 is not None:
            total_cost_bps_p90 = float(fee_bps) + max(0.0, float(slip_p90))
    except Exception:
        total_cost_bps_p90 = None

    window_min = int(_safe_int(ov.get("window_minutes", 60), 60))
    cutoff_ms = now_ms - int(max(1, window_min) * 60 * 1000)
    min_unreal = None
    min_unreal_bps = None
    samples = _read_jsonl(out_dir / "live_pnl_snapshot.jsonl", limit=5000)
    for r in samples:
        ts = _safe_int(r.get("ts_ms", 0), 0)
        if ts <= 0 or ts < cutoff_ms:
            continue
        acct = r.get("account", {}) if isinstance(r.get("account", {}), dict) else {}
        notional = _safe_float(acct.get("total_notional", 0.0), 0.0)
        unreal = _safe_float(acct.get("total_unrealized_pnl", 0.0), 0.0)
        if notional <= 0:
            continue
        if min_unreal is None or float(unreal) < float(min_unreal):
            min_unreal = float(unreal)
            min_unreal_bps = max(0.0, -float(unreal) / float(notional) * 10000.0)

    cap_funding_bps = ov.get("max_funding_loss_bps_of_cap", None)
    try:
        if cap_funding_bps is not None and funding_loss_bps is not None and float(funding_loss_bps) > float(cap_funding_bps):
            ok = False
            reasons.append(f"funding_loss_bps_of_cap={funding_loss_bps:.2f} cap={float(cap_funding_bps):.2f}")
    except Exception:
        pass

    cap_total_cost = ov.get("max_total_cost_bps_p90", None)
    try:
        if cap_total_cost is not None and total_cost_bps_p90 is not None and float(total_cost_bps_p90) > float(cap_total_cost):
            ok = False
            reasons.append(f"total_cost_bps_p90={float(total_cost_bps_p90):.2f} cap={float(cap_total_cost):.2f}")
    except Exception:
        pass

    cap_unreal = ov.get("max_unrealized_drawdown_bps", None)
    try:
        if cap_unreal is not None and min_unreal_bps is not None and float(min_unreal_bps) > float(cap_unreal):
            ok = False
            reasons.append(f"unrealized_drawdown_bps={float(min_unreal_bps):.2f} cap={float(cap_unreal):.2f}")
    except Exception:
        pass

    meta = {
        "enabled": True,
        "window_minutes": int(window_min),
        "cap_max_total_notional": cap,
        "funding": {"value": funding, "loss": funding_loss, "loss_bps_of_cap": funding_loss_bps},
        "cost": {"fee_bps": fee_bps, "adverse_slippage_bps_p90": slip_p90, "total_cost_bps_p90": total_cost_bps_p90},
        "unrealized": {"min_unrealized_pnl": min_unreal, "drawdown_bps": min_unreal_bps},
        "cfg": ov,
    }
    return bool(ok), reasons, meta


def _eval_one_window(out_dir: Path, cfg: dict, hours: float) -> dict:
    cutoff_ms = _window_cutoff_ms(float(hours))
    gate_cfg = cfg["gate"]
    risk_cfg = cfg["risk"]
    exec_cfg = cfg["exec"]

    gate = _gate_ok_rate(out_dir, cutoff_ms=cutoff_ms, lookback_runs=int(gate_cfg["runs_lookback"]))
    risk = _risk_counts(
        out_dir,
        cutoff_ms=cutoff_ms,
        ignore_substrings=list(risk_cfg["ignore_only_reduce_reason_substrings"]),
        ignore_exact=list(risk_cfg["ignore_only_reduce_reasons_exact"]),
    )
    ex = _exec_counts(out_dir, cutoff_ms=cutoff_ms)

    reasons: list[str] = []
    ok = True

    ok_rate = gate.get("ok_rate", None)
    if ok_rate is None:
        ok = False
        reasons.append("missing_gate_reports")
    elif float(ok_rate) < float(gate_cfg["ok_rate_min"]):
        ok = False
        reasons.append(f"gate_ok_rate={float(ok_rate):.3f} need>={float(gate_cfg['ok_rate_min']):.3f}")

    max_halt = int(risk_cfg["max_halt_events"])
    if int(risk.get("halt_events", 0)) > max_halt:
        ok = False
        reasons.append(f"halt_events={int(risk.get('halt_events',0))} cap={max_halt}")

    max_or = int(risk_cfg["max_real_only_reduce_events"])
    if int(risk.get("only_reduce_events", 0)) > max_or:
        ok = False
        reasons.append(f"real_only_reduce_events={int(risk.get('only_reduce_events',0))} cap={max_or}")

    min_final = int(exec_cfg["min_order_final_state_count"])
    if min_final > 0 and int(ex.get("order_final_state_count", 0) or 0) < min_final:
        ok = False
        reasons.append(f"order_final_state_count={int(ex.get('order_final_state_count',0))} need>={min_final}")

    if float(ex.get("order_error_rate", 0.0) or 0.0) > float(exec_cfg["max_order_error_rate"]):
        ok = False
        reasons.append(f"order_error_rate={float(ex.get('order_error_rate',0.0)):.6f} cap={float(exec_cfg['max_order_error_rate']):.6f}")

    if float(ex.get("timeout_order_rate", 0.0) or 0.0) > float(exec_cfg["max_timeout_order_rate"]):
        ok = False
        reasons.append(
            f"timeout_order_rate={float(ex.get('timeout_order_rate',0.0)):.6f} cap={float(exec_cfg['max_timeout_order_rate']):.6f}"
        )

    return {
        "window_hours": float(hours),
        "ok": bool(ok),
        "reasons": reasons,
        "gate": gate,
        "risk": risk,
        "exec": ex,
    }


def build_report(output_dir: str, cfg_path: str) -> dict:
    out_dir = Path(str(output_dir)).resolve()
    cfg_raw = _read_json(Path(cfg_path).resolve()) or {}
    cfg = _normalize_cfg(cfg_raw)

    windows = [float(x) for x in cfg["burn_windows_hours"]]
    evals = [_eval_one_window(out_dir, cfg, float(h)) for h in windows]

    long_h = max(windows) if windows else float(_cfg_get(cfg_raw, "window_hours", 24.0))
    long_eval = None
    for ev in evals:
        if abs(float(ev.get("window_hours", 0.0)) - float(long_h)) <= 1e-9:
            long_eval = ev
            break
    long_ok = bool(long_eval.get("ok", False)) if isinstance(long_eval, dict) else False

    short_fails = [ev for ev in evals if not bool(ev.get("ok", False)) and float(ev.get("window_hours", 0.0)) <= 6.0]
    freeze = (not long_ok) or bool(short_fails)
    freeze_reasons: list[str] = []
    for ev in short_fails:
        for r in ev.get("reasons", []) if isinstance(ev.get("reasons", []), list) else []:
            s = str(r or "").strip()
            if s:
                freeze_reasons.append(f"{float(ev.get('window_hours',0.0))}h:{s}")
    if not long_ok and isinstance(long_eval, dict):
        for r in long_eval.get("reasons", []) if isinstance(long_eval.get("reasons", []), list) else []:
            s = str(r or "").strip()
            if s:
                freeze_reasons.append(f"{float(long_h)}h:{s}")

    red_cfg = cfg.get("redlines", {}) if isinstance(cfg.get("redlines", {}), dict) else {}
    execq_rep = _read_json(out_dir / str(red_cfg.get("exec_quality_path", "exec_quality_redline_report.json")))
    cost_rep = _read_json(out_dir / str(red_cfg.get("cost_deviation_path", "cost_deviation_redline_report.json")))
    redlines_summary = {}
    if bool(red_cfg.get("enabled", False)):
        allow_missing = bool(red_cfg.get("allow_missing", False))
        max_age = int(red_cfg.get("max_age_sec", 2 * 24 * 3600) or 2 * 24 * 3600)

        def eval_one(name: str, rep: dict | None) -> tuple[bool, dict]:
            if not isinstance(rep, dict) or not rep:
                return bool(allow_missing), {"present": False}
            ts = rep.get("ts_ms", None)
            age = _age_sec(ts)
            ok = bool(rep.get("ok", False))
            fresh = (age is not None) and (float(age) <= float(max_age))
            return bool(ok and fresh), {"present": True, "ts_ms": ts, "age_sec": age, "ok": ok, "failed": rep.get("failed", None)}

        execq_ok, execq_meta = eval_one("exec_quality_redline", execq_rep)
        cost_ok, cost_meta = eval_one("cost_deviation_redline", cost_rep)
        redlines_summary = {"exec_quality": execq_meta, "cost_deviation": cost_meta, "cfg": red_cfg}

        if bool(red_cfg.get("require_exec_quality_ok", True)) and (not execq_ok):
            freeze = True
            freeze_reasons.append("redline_exec_quality_no_go")
        if bool(red_cfg.get("require_cost_deviation_ok", True)) and (not cost_ok):
            freeze = True
            freeze_reasons.append("redline_cost_deviation_no_go")

    short_ok, short_reasons, short_meta = _short_overlay_eval(out_dir, cfg_raw)
    if not bool(short_ok):
        freeze = True
        for r in short_reasons:
            freeze_reasons.append("short_overlay:" + str(r))

    return {
        "ts_ms": _now_ms(),
        "output_dir": out_dir.as_posix(),
        "cfg_path": Path(cfg_path).resolve().as_posix(),
        "windows": evals,
        "budget_ok": bool(long_ok),
        "budget_window_hours": float(long_h),
        "freeze_change": bool(freeze),
        "freeze_reasons": freeze_reasons,
        "redlines": redlines_summary,
        "short_overlay": short_meta,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/phase_e_error_budget_policy.json")
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "/var/lib/quant-sosofl/phase_e_current"
    out_dir = Path(output_dir).resolve()
    cfg_path = str(args.cfg or "").strip() or "configs/phase_e_error_budget_policy.json"
    rep = build_report(str(out_dir), cfg_path)

    out_json = Path(str(args.out_json)).resolve() if str(args.out_json or "").strip() else (out_dir / "error_budget_report.json")
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "report": out_json.as_posix(), "freeze_change": bool(rep.get("freeze_change", False))}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
