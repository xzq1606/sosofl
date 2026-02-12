import argparse
import csv
import json
import re
import time
from collections import Counter
from pathlib import Path


def _safe_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _safe_int(x, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return int(default)


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _load_jsonl(path: Path, limit: int = 200000) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return []
    if len(lines) > limit:
        lines = lines[-limit:]
    out: list[dict] = []
    for ln in lines:
        ln = (ln or "").strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


_BINANCE_ERR_RE = re.compile(r"\(\s*\d+\s*,\s*(-\d+)\s*,\s*'([^']+)'")


def _bucket_reason(reason: str) -> str:
    s = str(reason or "")
    if not s:
        return ""
    base = s
    probe = s
    if ":(" in s:
        base, rest = s.split(":(", 1)
        probe = "(" + rest
    m = _BINANCE_ERR_RE.search(probe)
    if m:
        code = str(m.group(1) or "").strip()
        msg = str(m.group(2) or "").strip()
        base = str(base).strip()
        msg = msg.replace("\n", " ").strip()
        if base:
            return f"{base}:BINANCE({code}):{msg}"
        return f"BINANCE({code}):{msg}"
    s2 = s.replace("\n", " ").strip()
    if len(s2) > 240:
        return s2[:240]
    return s2


def _window_cutoff_ms(hours: float) -> int:
    return int(time.time() * 1000) - int(float(hours) * 3600 * 1000)


def _load_stage(root: Path) -> str:
    obj = _load_json(root / "decision_bundle.json")
    if not isinstance(obj, dict):
        return "UNKNOWN"
    stage = str(obj.get("stage", "") or "").strip().upper()
    return stage or "UNKNOWN"


def _apply_stage_overrides(cfg: dict, stage: str) -> dict:
    out = dict(cfg or {})
    if not stage or stage == "UNKNOWN":
        return out
    ov = out.get("stage_overrides", None)
    if not isinstance(ov, dict):
        return out
    picked = ov.get(stage, None)
    if isinstance(picked, dict):
        out.update(picked)
    return out


def _latest_pnl_snapshot(root: Path) -> dict | None:
    rows = _load_jsonl(root / "pnl_snapshots.jsonl", limit=20000)
    rows.sort(key=lambda x: _safe_int(x.get("ts_ms", 0), 0))
    return rows[-1] if rows else None


def _gate_ok_rate(root: Path, lookback_runs: int, window_hours: float) -> dict:
    base = root / "acceptance_runs"
    if not base.exists():
        return {"ok_rate": None, "runs": 0, "recent": []}
    cutoff_ms = _window_cutoff_ms(window_hours)
    runs = sorted([p for p in base.iterdir() if p.is_dir()], key=lambda x: x.name, reverse=True)
    recent = []
    ok = 0
    considered = 0
    for d in runs:
        rep = _load_json(d / "production_gate_report.json")
        if not isinstance(rep, dict) or not rep:
            continue
        ts_ms = _safe_int(rep.get("ts_ms", 0), 0)
        if ts_ms and ts_ms < cutoff_ms:
            continue
        considered += 1
        if bool(rep.get("ok", False)):
            ok += 1
        recent.append(
            {
                "run_id": d.name,
                "ts_ms": ts_ms or None,
                "ok": bool(rep.get("ok", False)),
                "profile": rep.get("profile", None),
                "failed": rep.get("failed", None),
            }
        )
        if considered >= int(lookback_runs):
            break
    ok_rate = (float(ok) / float(considered)) if considered > 0 else None
    return {"ok_rate": ok_rate, "runs": int(considered), "recent": recent}


def _risk_real_only_reduce(
    root: Path,
    window_hours: float,
    ignore_substrings: list[str],
    ignore_exact: list[str],
    dependency_substrings: list[str] | None = None,
    dependency_exact: list[str] | None = None,
) -> dict:
    cutoff_ms = _window_cutoff_ms(window_hours)
    rows = _load_jsonl(root / "risk_events.jsonl", limit=200000)
    only_reduce = []
    halt = []
    for r in rows:
        ts_ms = _safe_int(r.get("ts_ms", 0), 0)
        if ts_ms < cutoff_ms:
            continue
        mode = str(r.get("new_mode", "") or "").upper()
        if mode == "ONLY_REDUCE":
            only_reduce.append(r)
        elif mode == "HALT":
            halt.append(r)
    ignored_benign = []
    dep = []
    internal = []
    internal_last_ts_ms = 0
    subs = [str(s).upper() for s in (ignore_substrings or []) if str(s).strip()]
    exc = [str(s) for s in (ignore_exact or []) if str(s).strip()]
    dep_subs = [str(s).upper() for s in (dependency_substrings or []) if str(s).strip()]
    dep_exc = [str(s) for s in (dependency_exact or []) if str(s).strip()]

    def is_dep(reason: str) -> bool:
        if reason in dep_exc:
            return True
        up = reason.upper()
        return bool(dep_subs) and any(s in up for s in dep_subs)

    for r in only_reduce:
        reason = str(r.get("reason", "") or "")
        up = reason.upper()
        if reason in exc:
            ignored_benign.append(r)
            continue
        if subs and any(s in up for s in subs):
            ignored_benign.append(r)
            continue
        if is_dep(reason):
            dep.append(r)
        else:
            internal.append(r)
            ts = _safe_int(r.get("ts_ms", 0), 0)
            if ts > internal_last_ts_ms:
                internal_last_ts_ms = ts
    reasons_internal = Counter([str(r.get("reason", "") or "") for r in internal])
    reasons_dep = Counter([str(r.get("reason", "") or "") for r in dep])
    reasons_internal_bucketed = Counter([_bucket_reason(str(r.get("reason", "") or "")) for r in internal])
    reasons_dep_bucketed = Counter([_bucket_reason(str(r.get("reason", "") or "")) for r in dep])
    return {
        "window_hours": float(window_hours),
        "only_reduce_events_raw": len(only_reduce),
        "only_reduce_events_ignored": int(len(ignored_benign) + len(dep)),
        "only_reduce_events": int(len(internal)),
        "halt_events": len(halt),
        "ignore_only_reduce_reason_substrings": subs,
        "ignore_only_reduce_reasons_exact": exc,
        "dependency_only_reduce_reason_substrings": dep_subs,
        "dependency_only_reduce_reasons_exact": dep_exc,
        "only_reduce_events_ignored_benign": int(len(ignored_benign)),
        "dependency_only_reduce_events": int(len(dep)),
        "internal_only_reduce_events": int(len(internal)),
        "internal_only_reduce_last_ts_ms": int(internal_last_ts_ms) if int(internal_last_ts_ms) > 0 else None,
        "top_reasons": dict(reasons_internal.most_common(20)),
        "top_dependency_reasons": dict(reasons_dep.most_common(20)),
        "top_reasons_bucketed": dict(reasons_internal_bucketed.most_common(20)),
        "top_dependency_reasons_bucketed": dict(reasons_dep_bucketed.most_common(20)),
    }


def _pnl_days(root: Path, window_days: int = 30) -> dict:
    p = root / "live_pnl_daily.csv"
    if not p.exists():
        return {"days": 0, "sum_net_income": 0.0, "nonzero_days": 0}
    rows = []
    try:
        with p.open("r", encoding="utf-8", newline="") as f:
            r = csv.DictReader(f)
            for row in r:
                if not isinstance(row, dict):
                    continue
                rows.append(row)
    except Exception:
        return {"days": 0, "sum_net_income": 0.0, "nonzero_days": 0}
    rows = rows[-int(window_days) :] if len(rows) > int(window_days) else rows
    s = 0.0
    nonzero = 0
    for row in rows:
        v = _safe_float(row.get("net_income", 0.0), 0.0)
        s += v
        if abs(v) > 1e-12:
            nonzero += 1
    return {"days": len(rows), "sum_net_income": float(s), "nonzero_days": int(nonzero)}


def build_report(output_dir: str, cfg_path: str) -> dict:
    root = Path(output_dir)
    stage = _load_stage(root)
    cfg_raw = _load_json(Path(cfg_path)) or {}
    cfg = _apply_stage_overrides(cfg_raw, stage)
    window_hours = float(cfg.get("window_hours", 24.0) or 24.0)
    gate_runs_lookback = int(cfg.get("gate_runs_lookback", 12) or 12)
    gate_ok_rate_min = float(cfg.get("gate_ok_rate_min", 0.9) or 0.9)
    require_soak_pass = bool(cfg.get("require_soak_pass", True))
    max_real_only_reduce_events = int(cfg.get("internal_only_reduce_events_cap", cfg.get("max_real_only_reduce_events", 0)) or 0)
    max_halt_events = int(cfg.get("max_halt_events", 0) or 0)
    unrealized_warn_abs = float(cfg.get("unrealized_warn_abs", 200.0) or 200.0)
    unrealized_stop_abs = float(cfg.get("unrealized_stop_abs", 500.0) or 500.0)
    min_pnl_days_for_small = int(cfg.get("min_pnl_days_for_small", 10) or 10)
    min_sum_net_income_for_small = float(cfg.get("min_sum_net_income_for_small", 0.0) or 0.0)
    weekly_min_sum_net_income_for_small = cfg.get("weekly_min_sum_net_income_for_small", None)
    weekly_max_drawdown_abs_for_small = cfg.get("weekly_max_drawdown_abs_for_small", None)
    weekly_min_gate_ok_rate_for_small = cfg.get("weekly_min_gate_ok_rate_for_small", None)
    weekly_max_timeout_order_rate_avg_for_small = cfg.get("weekly_max_timeout_order_rate_avg_for_small", None)
    weekly_max_order_error_total_for_small = cfg.get("weekly_max_order_error_total_for_small", None)
    ignore_substrings = cfg.get("ignore_only_reduce_reason_substrings", ["FORCED"]) or []
    ignore_exact = cfg.get("ignore_only_reduce_reasons_exact", []) or []
    dependency_substrings = cfg.get("dependency_only_reduce_reason_substrings", []) or []
    dependency_exact = cfg.get("dependency_only_reduce_reasons_exact", []) or []
    red = cfg.get("redlines", {}) if isinstance(cfg.get("redlines", {}), dict) else {}
    red_enabled = bool(red.get("enabled", False))
    red_allow_missing = bool(red.get("allow_missing", False))
    red_max_age_sec = int(red.get("max_age_sec", 2 * 24 * 3600) or 2 * 24 * 3600)
    red_require_execq = bool(red.get("require_exec_quality_ok", True))
    red_require_cost = bool(red.get("require_cost_deviation_ok", True))
    red_exec_path = str(red.get("exec_quality_path", "exec_quality_redline_report.json") or "exec_quality_redline_report.json")
    red_cost_path = str(red.get("cost_deviation_path", "cost_deviation_redline_report.json") or "cost_deviation_redline_report.json")

    soak = _load_json(root / "soak_summary.json")
    gate = _gate_ok_rate(root, gate_runs_lookback, window_hours)
    risk = _risk_real_only_reduce(root, window_hours, ignore_substrings, ignore_exact, dependency_substrings, dependency_exact)
    pnl_last = _latest_pnl_snapshot(root) or {}
    account = (pnl_last.get("account", {}) if isinstance(pnl_last, dict) else {}) or {}
    total_unreal = _safe_float(account.get("total_unrealized_pnl", 0.0), 0.0)
    pnl_hist = _pnl_days(root, window_days=30)
    weekly = _load_json(root / "weekly_profit_review.json") or {}
    weekly_pnl = weekly.get("pnl", {}) if isinstance(weekly.get("pnl", {}), dict) else {}
    weekly_gate = weekly.get("gate", {}) if isinstance(weekly.get("gate", {}), dict) else {}
    weekly_execq = weekly.get("exec_quality", {}) if isinstance(weekly.get("exec_quality", {}), dict) else {}
    weekly_summary = {
        "present": bool(weekly),
        "week": weekly.get("week", None) if isinstance(weekly, dict) else None,
        "sum_net_income": weekly_pnl.get("sum_net_income", None),
        "max_drawdown": weekly_pnl.get("max_drawdown", None),
        "gate_ok_rate": weekly_gate.get("ok_rate", None),
        "timeout_order_rate_avg": weekly_execq.get("timeout_order_rate_avg", None),
        "order_error_total": weekly_execq.get("order_error_total", None),
    }

    reasons = []
    ok = True
    soak_pass = (str((soak or {}).get("status", "")).upper() == "PASS") if isinstance(soak, dict) else False
    if require_soak_pass and (not soak_pass):
        ok = False
        reasons.append("soak_summary_not_pass")
    ok_rate = gate.get("ok_rate", None)
    if ok_rate is None:
        ok = False
        reasons.append("missing_gate_reports")
    elif float(ok_rate) < float(gate_ok_rate_min):
        ok = False
        reasons.append(f"gate_ok_rate={ok_rate:.3f} need>={gate_ok_rate_min:.3f}")
    if int(risk.get("halt_events", 0)) > int(max_halt_events):
        ok = False
        reasons.append(f"halt_events={int(risk.get('halt_events',0))} cap={int(max_halt_events)}")
    if int(risk.get("internal_only_reduce_events", risk.get("only_reduce_events", 0))) > int(max_real_only_reduce_events):
        ok = False
        reasons.append(
            f"internal_only_reduce_events={int(risk.get('internal_only_reduce_events',risk.get('only_reduce_events',0)))} cap={int(max_real_only_reduce_events)}"
        )
    if float(total_unreal) <= -float(unrealized_stop_abs):
        ok = False
        reasons.append(f"unrealized_pnl={total_unreal:.2f} stop_abs={unrealized_stop_abs:.2f}")
    elif float(total_unreal) <= -float(unrealized_warn_abs):
        reasons.append(f"unrealized_pnl={total_unreal:.2f} warn_abs={unrealized_warn_abs:.2f}")

    decision = "BLOCK"
    if ok:
        decision = "ALLOW_TINY"
        if int(pnl_hist.get("days", 0)) >= int(min_pnl_days_for_small) and float(pnl_hist.get("sum_net_income", 0.0)) >= float(min_sum_net_income_for_small):
            decision = "ALLOW_SMALL"

    if decision == "ALLOW_SMALL" and bool(weekly):
        weekly_block_reasons = []
        if weekly_min_sum_net_income_for_small is not None:
            if float(weekly_pnl.get("sum_net_income", 0.0) or 0.0) < float(weekly_min_sum_net_income_for_small):
                weekly_block_reasons.append(
                    f"weekly_sum_net_income={float(weekly_pnl.get('sum_net_income',0.0) or 0.0):.2f} need>={float(weekly_min_sum_net_income_for_small):.2f}"
                )
        if weekly_max_drawdown_abs_for_small is not None:
            if float(weekly_pnl.get("max_drawdown", 0.0) or 0.0) > float(weekly_max_drawdown_abs_for_small):
                weekly_block_reasons.append(
                    f"weekly_max_drawdown={float(weekly_pnl.get('max_drawdown',0.0) or 0.0):.2f} cap={float(weekly_max_drawdown_abs_for_small):.2f}"
                )
        if weekly_min_gate_ok_rate_for_small is not None:
            if float(weekly_gate.get("ok_rate", 0.0) or 0.0) < float(weekly_min_gate_ok_rate_for_small):
                weekly_block_reasons.append(
                    f"weekly_gate_ok_rate={float(weekly_gate.get('ok_rate',0.0) or 0.0):.3f} need>={float(weekly_min_gate_ok_rate_for_small):.3f}"
                )
        if weekly_max_timeout_order_rate_avg_for_small is not None:
            if float(weekly_execq.get("timeout_order_rate_avg", 0.0) or 0.0) > float(weekly_max_timeout_order_rate_avg_for_small):
                weekly_block_reasons.append(
                    f"weekly_timeout_order_rate_avg={float(weekly_execq.get('timeout_order_rate_avg',0.0) or 0.0):.6f} cap={float(weekly_max_timeout_order_rate_avg_for_small):.6f}"
                )
        if weekly_max_order_error_total_for_small is not None:
            if int(weekly_execq.get("order_error_total", 0) or 0) > int(weekly_max_order_error_total_for_small):
                weekly_block_reasons.append(
                    f"weekly_order_error_total={int(weekly_execq.get('order_error_total',0) or 0)} cap={int(weekly_max_order_error_total_for_small)}"
                )
        if weekly_block_reasons:
            decision = "ALLOW_TINY"
            reasons.extend(weekly_block_reasons)

    def _age_sec(ts_ms) -> float | None:
        try:
            ts = int(ts_ms or 0)
        except Exception:
            ts = 0
        if ts <= 0:
            return None
        return float(int(time.time() * 1000) - ts) / 1000.0

    execq_red = _load_json(root / red_exec_path) if (root / red_exec_path).exists() else {}
    cost_red = _load_json(root / red_cost_path) if (root / red_cost_path).exists() else {}
    redlines = {"enabled": bool(red_enabled), "cfg": red, "exec_quality": {"present": bool(execq_red)}, "cost_deviation": {"present": bool(cost_red)}}
    if red_enabled:
        def eval_one(rep: dict) -> tuple[bool, dict]:
            if not isinstance(rep, dict) or not rep:
                return bool(red_allow_missing), {"present": False}
            ts = rep.get("ts_ms", None)
            age = _age_sec(ts)
            rep_ok = bool(rep.get("ok", False))
            fresh = (age is not None) and (float(age) <= float(red_max_age_sec))
            meta = {"present": True, "ts_ms": ts, "age_sec": age, "ok": rep_ok, "failed": rep.get("failed", None)}
            return bool(rep_ok and fresh), meta

        execq_ok, execq_meta = eval_one(execq_red)
        cost_ok, cost_meta = eval_one(cost_red)
        redlines["exec_quality"] = execq_meta
        redlines["cost_deviation"] = cost_meta
        if red_require_execq and (not execq_ok):
            ok = False
            decision = "BLOCK"
            reasons.append("redline_exec_quality_no_go")
        if red_require_cost and (not cost_ok):
            ok = False
            decision = "BLOCK"
            reasons.append("redline_cost_deviation_no_go")

    return {
        "ts_ms": int(time.time() * 1000),
        "output_dir": str(root).replace("\\", "/"),
        "cfg_path": str(cfg_path).replace("\\", "/"),
        "stage": stage,
        "ok": bool(ok),
        "decision": str(decision),
        "reasons": reasons,
        "inputs": {
            "window_hours": float(window_hours),
            "gate_runs_lookback": int(gate_runs_lookback),
            "gate_ok_rate_min": float(gate_ok_rate_min),
            "require_soak_pass": bool(require_soak_pass),
            "internal_only_reduce_events_cap": int(max_real_only_reduce_events),
            "max_halt_events": int(max_halt_events),
            "unrealized_warn_abs": float(unrealized_warn_abs),
            "unrealized_stop_abs": float(unrealized_stop_abs),
            "min_pnl_days_for_small": int(min_pnl_days_for_small),
            "min_sum_net_income_for_small": float(min_sum_net_income_for_small),
            "weekly_min_sum_net_income_for_small": weekly_min_sum_net_income_for_small,
            "weekly_max_drawdown_abs_for_small": weekly_max_drawdown_abs_for_small,
            "weekly_min_gate_ok_rate_for_small": weekly_min_gate_ok_rate_for_small,
            "weekly_max_timeout_order_rate_avg_for_small": weekly_max_timeout_order_rate_avg_for_small,
            "weekly_max_order_error_total_for_small": weekly_max_order_error_total_for_small,
            "dependency_only_reduce_reason_substrings": [str(s) for s in (dependency_substrings or []) if str(s).strip()],
            "dependency_only_reduce_reasons_exact": [str(s) for s in (dependency_exact or []) if str(s).strip()],
        },
        "gate": gate,
        "risk": risk,
        "soak": {
            "status": (soak or {}).get("status") if isinstance(soak, dict) else None,
            "reasons": (soak or {}).get("reasons") if isinstance(soak, dict) else None,
        },
        "pnl_last": {
            "ts_ms": pnl_last.get("ts_ms", None) if isinstance(pnl_last, dict) else None,
            "total_notional": account.get("total_notional", None),
            "positions_count": account.get("positions_count", None),
            "total_unrealized_pnl": float(total_unreal),
        },
        "pnl_30d": pnl_hist,
        "weekly_profit_review": weekly_summary,
        "redlines": redlines,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/capital_readiness_policy.json")
    args = ap.parse_args()
    if args.output_dir:
        out = str(args.output_dir).strip()
    else:
        try:
            from tools.runtime_env import get_output_dir

            out = get_output_dir()
        except Exception:
            out = "reports"
    out = out.replace("\\", "/").strip() or "reports"
    rep = build_report(out, str(args.cfg))
    p = Path(out) / "capital_readiness_report.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {p.as_posix()}")


if __name__ == "__main__":
    main()
