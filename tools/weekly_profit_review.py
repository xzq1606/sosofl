import argparse
import csv
import json
import os
import time
from collections import Counter
from datetime import date, datetime, timedelta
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


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _read_jsonl(path: Path, limit: int = 200000) -> list[dict]:
    if not path.exists():
        return []
    out: list[dict] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return out
    if len(lines) > limit:
        lines = lines[-limit:]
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


def _iso_week_id(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{int(w):02d}"


def _parse_date(s: str) -> date | None:
    try:
        return datetime.strptime(str(s).strip(), "%Y-%m-%d").date()
    except Exception:
        return None


def _latest_pnl_snapshot(root: Path) -> dict:
    rows = _read_jsonl(root / "pnl_snapshots.jsonl", limit=20000)
    rows.sort(key=lambda x: _safe_int(x.get("ts_ms", 0), 0))
    return rows[-1] if rows else {}


def _week_window(end_utc: date | None = None) -> tuple[date, date]:
    d = end_utc or datetime.utcnow().date()
    start = d - timedelta(days=6)
    return start, d


def _pnl_week(root: Path, start_d: date, end_d: date) -> dict:
    p = root / "live_pnl_daily.csv"
    if not p.exists():
        return {"rows": 0, "sum_net_income": 0.0, "pos_days": 0, "neg_days": 0, "nonzero_days": 0, "days": []}
    days = []
    try:
        with p.open("r", encoding="utf-8", newline="") as f:
            r = csv.DictReader(f)
            for row in r:
                d = _parse_date(row.get("date", ""))
                if not d:
                    continue
                if d < start_d or d > end_d:
                    continue
                v = _safe_float(row.get("net_income", 0.0), 0.0)
                days.append({"date": d.isoformat(), "net_income": float(v)})
    except Exception:
        return {"rows": 0, "sum_net_income": 0.0, "pos_days": 0, "neg_days": 0, "nonzero_days": 0, "days": []}
    s = 0.0
    pos = 0
    neg = 0
    nonzero = 0
    eq = 0.0
    curve = []
    for x in sorted(days, key=lambda z: z["date"]):
        v = float(x["net_income"])
        s += v
        if v > 0:
            pos += 1
        elif v < 0:
            neg += 1
        if abs(v) > 1e-12:
            nonzero += 1
        eq += v
        curve.append({"date": x["date"], "equity": float(eq), "net_income": float(v)})
    max_eq = -1e18
    max_dd = 0.0
    for pt in curve:
        e = float(pt["equity"])
        if e > max_eq:
            max_eq = e
        dd = max_eq - e
        if dd > max_dd:
            max_dd = dd
    return {
        "rows": len(days),
        "sum_net_income": float(s),
        "pos_days": int(pos),
        "neg_days": int(neg),
        "nonzero_days": int(nonzero),
        "equity_curve": curve,
        "max_drawdown": float(max_dd),
        "days": days,
    }


def _risk_week(root: Path, start_ms: int, end_ms: int) -> dict:
    rows = _read_jsonl(root / "risk_events.jsonl", limit=200000)
    modes = Counter()
    reasons = Counter()
    for r in rows:
        ts = _safe_int(r.get("ts_ms", 0), 0)
        if ts < start_ms or ts > end_ms:
            continue
        modes[str(r.get("new_mode", "UNKNOWN"))] += 1
        reasons[str(r.get("reason", "UNKNOWN"))] += 1
    return {"modes": dict(modes.most_common(20)), "reasons": dict(reasons.most_common(50))}


def _gate_week(root: Path, start_ms: int, end_ms: int) -> dict:
    base = root / "acceptance_runs"
    if not base.exists():
        return {"runs": 0, "ok": 0, "ok_rate": None, "by_profile": {}, "failed_step_hist": {}, "fatal_error_hist": {}}
    ok = 0
    runs = 0
    by_profile = Counter()
    failed_steps = Counter()
    fatal_errors = Counter()

    def fatal_key(s: str) -> str:
        t = str(s or "").strip()
        if not t:
            return "UNKNOWN"
        lo = t.lower()
        if "drill" in lo:
            return "drill_env_detected"
        if "secret" in lo or "api key" in lo or "binance" in lo:
            return "missing_or_invalid_secrets"
        if ":" in t:
            return (t.split(":", 1)[0] or "").strip() or "OTHER"
        return (t[:60] if len(t) > 60 else t)

    for d in base.iterdir():
        if not d.is_dir():
            continue
        rep = _read_json(d / "production_gate_report.json")
        if not rep:
            continue
        ts = _safe_int(rep.get("ts_ms", 0), 0)
        if ts < start_ms or ts > end_ms:
            continue
        runs += 1
        if bool(rep.get("ok", False)):
            ok += 1
        else:
            fs = rep.get("failed", []) if isinstance(rep.get("failed", []), list) else []
            for x in fs:
                k = str(x or "").strip()
                if k:
                    failed_steps[k] += 1
            fe = str(rep.get("fatal_error", "") or "").strip()
            if fe:
                fatal_errors[fatal_key(fe)] += 1
        by_profile[str(rep.get("profile", "") or "UNKNOWN")] += 1
    ok_rate = (float(ok) / float(runs)) if runs > 0 else None
    return {
        "runs": int(runs),
        "ok": int(ok),
        "ok_rate": ok_rate,
        "by_profile": dict(by_profile.most_common(30)),
        "failed_step_hist": dict(failed_steps.most_common(50)),
        "fatal_error_hist": dict(fatal_errors.most_common(50)),
    }


def _exec_quality_week(root: Path, start_d: date, end_d: date) -> dict:
    metrics = []
    for p in root.glob("exec_quality_daily_*.json"):
        obj = _read_json(p)
        d = _parse_date(obj.get("date", "")) if isinstance(obj, dict) else None
        if not d or d < start_d or d > end_d:
            continue
        m = obj.get("metrics", {}) if isinstance(obj.get("metrics", {}), dict) else {}
        metrics.append(m)
    if not metrics:
        return {"days": 0}
    def avg(key: str) -> float:
        vals = [float(m.get(key, 0.0) or 0.0) for m in metrics]
        return float(sum(vals) / float(len(vals))) if vals else 0.0
    def ssum(key: str) -> int:
        vals = [int(m.get(key, 0) or 0) for m in metrics]
        return int(sum(vals))
    return {
        "days": len(metrics),
        "avg_slippage_bps": avg("avg_slippage_bps"),
        "p90_slippage_bps": avg("p90_slippage_bps"),
        "fill_rate_avg": avg("fill_rate"),
        "cancel_rate_avg": avg("cancel_rate"),
        "orders_total": ssum("orders"),
        "fills_total": ssum("fills"),
        "order_error_total": ssum("order_error_count"),
        "timeout_order_total": ssum("timeout_order_count"),
        "timeout_order_rate_avg": avg("timeout_order_rate"),
    }


def build_report(output_dir: str) -> dict:
    root = Path(output_dir)
    start_d, end_d = _week_window()
    start_ms = int(datetime.combine(start_d, datetime.min.time()).timestamp() * 1000)
    end_ms = int((datetime.combine(end_d, datetime.max.time()).timestamp()) * 1000)
    week_id = _iso_week_id(end_d)

    pnl = _pnl_week(root, start_d, end_d)
    pnl_last = _latest_pnl_snapshot(root)
    account = (pnl_last.get("account", {}) if isinstance(pnl_last, dict) else {}) or {}
    soak = _read_json(root / "soak_summary.json")
    cost_dev = _read_json(root / "cost_deviation_report.json") if (root / "cost_deviation_report.json").exists() else {}
    execq_redline = _read_json(root / "exec_quality_redline_report.json") if (root / "exec_quality_redline_report.json").exists() else {}
    cost_redline = _read_json(root / "cost_deviation_redline_report.json") if (root / "cost_deviation_redline_report.json").exists() else {}
    cap_readiness = _read_json(root / "capital_readiness_report.json") if (root / "capital_readiness_report.json").exists() else {}
    screening = _read_json(root / "strategy_screening_report.json") if (root / "strategy_screening_report.json").exists() else {}
    overlay_cal = _read_json(root / "options_expiry_overlay_calibration_report.json") if (root / "options_expiry_overlay_calibration_report.json").exists() else {}
    cfg = _read_json(Path("configs/weekly_profit_review_policy.json").resolve())

    gate = _gate_week(root, start_ms, end_ms)
    risk = _risk_week(root, start_ms, end_ms)
    execq = _exec_quality_week(root, start_d, end_d)

    m14_cfg_path = Path("configs/m14_acceptance.json").resolve()
    m14_cfg = _read_json(m14_cfg_path) if m14_cfg_path.exists() else {}
    m14_profit = _read_json(root / "m14_profitability_report.json") if (root / "m14_profitability_report.json").exists() else {}
    m14_cal = _read_json(root / "m14_calibration_report.json") if (root / "m14_calibration_report.json").exists() else {}

    thresholds = {
        "min_weekly_sum_net_income_for_small": cfg.get("min_weekly_sum_net_income_for_small", 0.0),
        "max_weekly_drawdown_abs_for_small": cfg.get("max_weekly_drawdown_abs_for_small", 1000.0),
        "min_weekly_gate_ok_rate_for_small": cfg.get("min_weekly_gate_ok_rate_for_small", 0.9),
        "max_weekly_timeout_order_rate_avg_for_small": cfg.get("max_weekly_timeout_order_rate_avg_for_small", 0.02),
        "max_weekly_order_error_total_for_small": cfg.get("max_weekly_order_error_total_for_small", 10),
        "max_weekly_halt_events_for_small": cfg.get("max_weekly_halt_events_for_small", 0),
        "max_weekly_only_reduce_events_for_small": cfg.get("max_weekly_only_reduce_events_for_small", 0),
    }

    reasons: list[str] = []
    decision = "BLOCK"
    sum_net = _safe_float(pnl.get("sum_net_income", 0.0), 0.0)
    max_dd = _safe_float(pnl.get("max_drawdown", 0.0), 0.0)
    ok_rate = gate.get("ok_rate", None)
    only_reduce_cnt = _safe_int(risk.get("modes", {}).get("ONLY_REDUCE", 0) if isinstance(risk.get("modes", {}), dict) else 0, 0)
    halt_cnt = _safe_int(risk.get("modes", {}).get("HALT", 0) if isinstance(risk.get("modes", {}), dict) else 0, 0)

    if int(pnl.get("rows", 0) or 0) <= 0:
        reasons.append("missing_live_pnl_daily")
    if ok_rate is None:
        reasons.append("missing_gate_reports_in_week")

    if not reasons:
        decision = "ALLOW_TINY"
        if sum_net < float(thresholds["min_weekly_sum_net_income_for_small"]):
            reasons.append(f"weekly_sum_net_income={sum_net:.2f} need>={float(thresholds['min_weekly_sum_net_income_for_small']):.2f}")
        if max_dd > float(thresholds["max_weekly_drawdown_abs_for_small"]):
            reasons.append(f"weekly_max_drawdown={max_dd:.2f} cap={float(thresholds['max_weekly_drawdown_abs_for_small']):.2f}")
        if ok_rate is not None and float(ok_rate) < float(thresholds["min_weekly_gate_ok_rate_for_small"]):
            reasons.append(f"weekly_gate_ok_rate={float(ok_rate):.3f} need>={float(thresholds['min_weekly_gate_ok_rate_for_small']):.3f}")
        if _safe_float(execq.get("timeout_order_rate_avg", 0.0), 0.0) > float(thresholds["max_weekly_timeout_order_rate_avg_for_small"]):
            reasons.append(
                f"weekly_timeout_order_rate_avg={_safe_float(execq.get('timeout_order_rate_avg',0.0),0.0):.6f} cap={float(thresholds['max_weekly_timeout_order_rate_avg_for_small']):.6f}"
            )
        if _safe_int(execq.get("order_error_total", 0), 0) > int(thresholds["max_weekly_order_error_total_for_small"]):
            reasons.append(
                f"weekly_order_error_total={_safe_int(execq.get('order_error_total',0),0)} cap={int(thresholds['max_weekly_order_error_total_for_small'])}"
            )
        if int(halt_cnt) > int(thresholds["max_weekly_halt_events_for_small"]):
            reasons.append(f"weekly_halt_events={int(halt_cnt)} cap={int(thresholds['max_weekly_halt_events_for_small'])}")
        if int(only_reduce_cnt) > int(thresholds["max_weekly_only_reduce_events_for_small"]):
            reasons.append(f"weekly_only_reduce_events={int(only_reduce_cnt)} cap={int(thresholds['max_weekly_only_reduce_events_for_small'])}")
        if not reasons:
            decision = "ALLOW_SMALL"

    m14_review_actions: list[dict] = []
    try:
        current_min = _safe_float(m14_cfg.get("min_sum_net_income", 0.0), 0.0)
        if decision == "ALLOW_SMALL" and current_min <= 0.0 and sum_net > 0.0 and max_dd <= float(thresholds["max_weekly_drawdown_abs_for_small"]) * 0.5:
            target = round(max(0.0, float(sum_net) * 0.25), 3)
            if target > current_min:
                m14_review_actions.append({"action": "CONSIDER_TIGHTEN_M14_MIN_SUM_NET_INCOME", "reason": f"weekly_sum_net_income={sum_net:.2f} propose_min_sum_net_income={target}"})
    except Exception:
        m14_review_actions = []

    return {
        "ok": True,
        "ts_ms": int(time.time() * 1000),
        "output_dir": str(root).replace("\\", "/"),
        "week": week_id,
        "window": {"start_date": start_d.isoformat(), "end_date": end_d.isoformat()},
        "pnl": pnl,
        "pnl_last": {
            "ts_ms": pnl_last.get("ts_ms", None) if isinstance(pnl_last, dict) else None,
            "total_notional": account.get("total_notional", None),
            "positions_count": account.get("positions_count", None),
            "total_unrealized_pnl": _safe_float(account.get("total_unrealized_pnl", 0.0), 0.0),
        },
        "soak_summary": {"status": soak.get("status"), "reasons": soak.get("reasons")} if isinstance(soak, dict) else {},
        "gate": gate,
        "risk": risk,
        "exec_quality": execq,
        "cost_deviation": cost_dev,
        "exec_quality_redline": execq_redline,
        "cost_deviation_redline": cost_redline,
        "m14": {
            "cfg_path": m14_cfg_path.as_posix(),
            "cfg": m14_cfg,
            "profitability_report": {"present": bool(m14_profit), "path": (root / "m14_profitability_report.json").as_posix(), "summary": {"ok": m14_profit.get("ok"), "status": m14_profit.get("status"), "window_days": m14_profit.get("window_days"), "days_covered": m14_profit.get("days_covered"), "sum_net_income": m14_profit.get("sum_net_income"), "max_drawdown_abs": m14_profit.get("max_drawdown_abs"), "latest_date": m14_profit.get("latest_date")}},
            "calibration_report": {"present": bool(m14_cal), "path": (root / "m14_calibration_report.json").as_posix(), "recommended_cfg": (m14_cal.get("recommended_cfg") if isinstance(m14_cal, dict) else None)},
            "calibration_evidence_md": (root / "m14_calibration_evidence.md").as_posix(),
            "review_actions": m14_review_actions,
        },
        "options_expiry_overlay_calibration": {
            "present": bool(overlay_cal),
            "ts_ms": overlay_cal.get("ts_ms", None) if isinstance(overlay_cal, dict) else None,
            "summary": overlay_cal.get("summary", None) if isinstance(overlay_cal, dict) else None,
            "recommendations": overlay_cal.get("recommendations", None) if isinstance(overlay_cal, dict) else None,
        },
        "strategy_screening": {
            "present": bool(screening),
            "ts_ms": screening.get("ts_ms", None) if isinstance(screening, dict) else None,
            "global_top": screening.get("global_top", None) if isinstance(screening, dict) else None,
        },
        "capital_readiness": {"present": bool(cap_readiness), "decision": cap_readiness.get("decision"), "ok": cap_readiness.get("ok"), "ts_ms": cap_readiness.get("ts_ms")},
        "capital_decision": decision,
        "capital_reasons": reasons,
        "capital_thresholds": thresholds,
        "limitations": [
            "daily net_income is realized income; unrealized pnl is point-in-time",
            "max_drawdown computed on realized equity curve in selected window",
        ],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()
    if args.output_dir:
        out = str(args.output_dir).strip()
    else:
        out = str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out = out.replace("\\", "/").strip() or "reports"
    rep = build_report(out)
    week = str(rep.get("week", "") or "weekly").strip() or "weekly"
    p = Path(str(args.out_json)).resolve() if str(args.out_json or "").strip() else (Path(out) / f"weekly_profit_review_{week}.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    p_latest = Path(out) / "weekly_profit_review.json"
    p_latest.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {p.as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
