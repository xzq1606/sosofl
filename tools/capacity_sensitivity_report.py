from __future__ import annotations

import argparse
import json
import math
import os
import time
from pathlib import Path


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


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _to_float(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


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


def _pick_floor_bps(out_root: Path) -> tuple[float | None, dict]:
    rep = _read_json(out_root / "effective_cost_floor_report.json")
    if not isinstance(rep, dict) or not rep:
        return None, {"path": (out_root / "effective_cost_floor_report.json").as_posix(), "present": False}
    floor = _to_float(rep.get("effective_cost_floor_bps", None), None)
    return (
        float(floor) if floor is not None else None,
        {"path": (out_root / "effective_cost_floor_report.json").as_posix(), "present": True, "ts_ms": rep.get("ts_ms"), "age_sec": _age_sec(_to_float(rep.get("ts_ms"), None))},
    )


def _pick_risk_budget(out_root: Path) -> tuple[dict, dict]:
    rep = _read_json(out_root / "risk_budget_report.json")
    if not isinstance(rep, dict) or not rep:
        return {}, {"path": (out_root / "risk_budget_report.json").as_posix(), "present": False}
    return rep, {"path": (out_root / "risk_budget_report.json").as_posix(), "present": True, "ts_ms": rep.get("ts_ms"), "age_sec": _age_sec(_to_float(rep.get("ts_ms"), None))}


def _pick_profitability(out_root: Path) -> tuple[dict, dict]:
    rep = _read_json(out_root / "m14_profitability_report.json")
    if not isinstance(rep, dict) or not rep:
        return {}, {"path": (out_root / "m14_profitability_report.json").as_posix(), "present": False}
    return rep, {"path": (out_root / "m14_profitability_report.json").as_posix(), "present": True, "ts_ms": rep.get("ts_ms"), "age_sec": _age_sec(_to_float(rep.get("ts_ms"), None))}


def _predict_cost_floor_bps(base_floor_bps: float | None, scale_mult: float, *, alpha: float, max_mult: float) -> float | None:
    if base_floor_bps is None:
        return None
    m = float(max(0.01, scale_mult))
    m = float(min(m, float(max_mult)))
    if m <= 1.0:
        return float(base_floor_bps)
    a = float(max(0.0, min(3.0, alpha)))
    return float(base_floor_bps) * float(m**a)


def _net_edge_bps_per_day(profit: dict, *, total_notional: float | None) -> float | None:
    if not isinstance(profit, dict) or not profit:
        return None
    dn = _to_float(profit.get("days_covered", None), None)
    sn = _to_float(profit.get("sum_net_income", None), None)
    if dn is None or sn is None:
        return None
    if dn <= 0:
        return None
    if total_notional is None or float(total_notional) <= 0:
        return None
    return float(sn) / float(dn) / float(total_notional) * 10000.0


def build_report(output_dir: str, cfg_path: str) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    mode = str(cfg.get("mode", "observe") or "observe").strip().lower() or "observe"
    inputs_cfg = cfg.get("inputs", {}) if isinstance(cfg.get("inputs", {}), dict) else {}
    limits_cfg = cfg.get("limits", {}) if isinstance(cfg.get("limits", {}), dict) else {}
    actions_cfg = cfg.get("actions", {}) if isinstance(cfg.get("actions", {}), dict) else {}

    base_floor_bps, src_floor = _pick_floor_bps(out_root)
    rb, src_rb = _pick_risk_budget(out_root)
    pr, src_pr = _pick_profitability(out_root)

    rb_lim = rb.get("limits", {}) if isinstance(rb.get("limits", {}), dict) else {}
    rb_met = rb.get("metrics", {}) if isinstance(rb.get("metrics", {}), dict) else {}
    max_total_notional = _to_float(rb_lim.get("max_total_notional", None), None)
    current_notional = _to_float(rb_met.get("total_notional", None), None)
    cur_util = _to_float(rb_met.get("total_notional_utilization", None), None)

    alpha = float(limits_cfg.get("cost_scale_alpha", 0.5) or 0.5)
    max_scale_mult = float(limits_cfg.get("max_scale_mult", 10.0) or 10.0)
    min_size_mult = float(limits_cfg.get("min_size_mult_at_target", 0.5) or 0.5)
    critical_floor_bps = _to_float(limits_cfg.get("critical_cost_floor_bps", None), None)
    warn_floor_bps = _to_float(limits_cfg.get("warn_cost_floor_bps", None), None)
    max_pbo = _to_float(limits_cfg.get("max_pbo", None), None)

    target_utils = limits_cfg.get("target_utils", [0.3, 0.5, 0.8, 1.0])
    if not isinstance(target_utils, list) or not target_utils:
        target_utils = [0.5, 1.0]
    target_utils_f = []
    for x in target_utils:
        v = _to_float(x, None)
        if v is None:
            continue
        if v <= 0:
            continue
        target_utils_f.append(float(min(2.0, v)))
    if not target_utils_f:
        target_utils_f = [0.5, 1.0]

    try:
        from tools.effective_cost_floor_report import compute_size_mult
    except Exception:
        compute_size_mult = None

    effective_thresholds = _read_json(out_root / "effective_cost_floor_report.json").get("thresholds", {}) if src_floor.get("present") else {}
    warn_bps = _to_float(effective_thresholds.get("warn_bps", None), None)
    critical_bps = _to_float(effective_thresholds.get("critical_bps", None), None)
    min_mult = _to_float((_read_json(out_root / "effective_cost_floor_report.json").get("sizing", {}) or {}).get("min_mult", None), None)
    if warn_floor_bps is not None:
        warn_bps = warn_floor_bps
    if critical_floor_bps is not None:
        critical_bps = critical_floor_bps
    if warn_bps is None:
        warn_bps = _to_float(os.environ.get("EFFECTIVE_COST_FLOOR_WARN_BPS", "8.0"), 8.0) or 8.0
    if critical_bps is None:
        critical_bps = _to_float(os.environ.get("EFFECTIVE_COST_FLOOR_CRITICAL_BPS", "12.0"), 12.0) or 12.0
    if min_mult is None:
        min_mult = _to_float(os.environ.get("EFFECTIVE_COST_FLOOR_SIZING_MIN_MULT", "0.25"), 0.25) or 0.25

    net_edge_bps_day = _net_edge_bps_per_day(pr, total_notional=current_notional)
    funding_sum = None
    inc = pr.get("income", {}) if isinstance(pr.get("income", {}), dict) else {}
    if isinstance(inc, dict):
        funding_sum = _to_float(inc.get("funding_sum_usdt", None), None)

    scenarios = []
    worst = {"predicted_floor_bps": None, "predicted_size_mult": None, "target_notional": None, "scale_mult": None}
    for util in target_utils_f:
        target_notional = float(max_total_notional) * float(util) if max_total_notional is not None else None
        if target_notional is None or target_notional <= 0:
            continue
        if current_notional is None or current_notional <= 0:
            scale_mult = None
        else:
            scale_mult = float(target_notional) / float(current_notional)
        pred_floor = _predict_cost_floor_bps(base_floor_bps, float(scale_mult or 1.0), alpha=float(alpha), max_mult=float(max_scale_mult))
        pred_mult = None
        if callable(compute_size_mult):
            pred_mult = compute_size_mult(effective_cost_floor_bps=pred_floor, warn_bps=float(warn_bps), critical_bps=float(critical_bps), min_mult=float(min_mult))
        sc = {
            "target_util": float(util),
            "target_notional": float(target_notional),
            "scale_mult": float(scale_mult) if scale_mult is not None else None,
            "predicted_cost_floor_bps": float(pred_floor) if pred_floor is not None else None,
            "predicted_size_mult": float(pred_mult) if pred_mult is not None else None,
        }
        scenarios.append(sc)
        if pred_floor is not None:
            cur_worst = _to_float(worst.get("predicted_floor_bps", None), None)
            if cur_worst is None or float(pred_floor) > float(cur_worst):
                worst = {
                    "predicted_floor_bps": float(pred_floor),
                    "predicted_size_mult": float(pred_mult) if pred_mult is not None else None,
                    "target_notional": float(target_notional),
                    "scale_mult": float(scale_mult) if scale_mult is not None else None,
                }

    reasons: list[str] = []
    warnings: list[str] = []
    if base_floor_bps is None:
        warnings.append("missing_effective_cost_floor_bps")
    if max_total_notional is None:
        warnings.append("missing_max_total_notional")
    if current_notional is None:
        warnings.append("missing_current_total_notional")

    worst_floor = _to_float(worst.get("predicted_floor_bps", None), None)
    worst_mult = _to_float(worst.get("predicted_size_mult", None), None)

    if worst_floor is not None and critical_bps is not None and float(worst_floor) >= float(critical_bps):
        reasons.append(f"predicted_cost_floor_bps={worst_floor:.4f} >= critical={float(critical_bps):.4f}")
    elif worst_floor is not None and warn_bps is not None and float(worst_floor) >= float(warn_bps):
        warnings.append(f"predicted_cost_floor_bps={worst_floor:.4f} >= warn={float(warn_bps):.4f}")

    if worst_mult is not None and float(worst_mult) < float(min_size_mult):
        reasons.append(f"predicted_size_mult={worst_mult:.4f} < min_size_mult_at_target={float(min_size_mult):.4f}")

    if net_edge_bps_day is None:
        warnings.append("missing_net_edge_bps_per_day_proxy")
    elif worst_floor is not None and float(net_edge_bps_day) <= 0:
        reasons.append(f"net_edge_bps_per_day_proxy={net_edge_bps_day:.6f} <= 0")
    elif worst_floor is not None and float(net_edge_bps_day) < float(worst_floor) / 10000.0:
        warnings.append("net_edge_proxy_smaller_than_predicted_cost_floor")

    status = "PASS"
    if reasons:
        status = "FAIL"
    elif warnings:
        status = "WARN"
    if mode == "observe" and status == "FAIL":
        status = "WARN"

    warn_action = str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
    fail_action = str(actions_cfg.get("fail_action", "DO_NOT_UPGRADE") or "DO_NOT_UPGRADE").strip().upper()
    suggested_actions: list[dict] = []
    if status == "FAIL":
        suggested_actions.append({"action": fail_action, "reason": "capacity_sensitivity_fail"})
        suggested_actions.append({"action": "REDUCE_POSITION_SIZE", "reason": "capacity_sensitivity_fail"})
    elif status == "WARN":
        suggested_actions.append({"action": warn_action, "reason": "capacity_sensitivity_warn"})

    return {
        "schema": "capacity_sensitivity_report_v1",
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "mode": mode,
        "status": status,
        "ok": status in {"PASS", "WARN"},
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "inputs": {
            "sources": {"effective_cost_floor_report": src_floor, "risk_budget_report": src_rb, "m14_profitability_report": src_pr},
            "cost_scale_alpha": float(alpha),
            "max_scale_mult": float(max_scale_mult),
            "target_utils": target_utils_f,
        },
        "thresholds": {
            "warn_cost_floor_bps": float(warn_bps),
            "critical_cost_floor_bps": float(critical_bps),
            "min_size_mult_at_target": float(min_size_mult),
        },
        "baseline": {
            "effective_cost_floor_bps": float(base_floor_bps) if base_floor_bps is not None else None,
            "risk_budget": {"current_total_notional": current_notional, "max_total_notional": max_total_notional, "current_util": cur_util},
            "profitability": {"net_edge_bps_per_day_proxy": net_edge_bps_day, "funding_sum_usdt": funding_sum},
        },
        "scenarios": scenarios,
        "worst_case": worst,
        "limitations": [
            "This report predicts cost floor scaling by a simple power-law (scale_mult^alpha); calibrate alpha using live data.",
            "net_edge_bps_per_day_proxy uses current_total_notional as denominator; it is only a proxy for edge per notional.",
            "If inputs are missing, the report degrades to WARN to avoid blocking solely due to missing files.",
        ],
    }


def _render_md(rep: dict) -> str:
    b = rep.get("baseline", {}) if isinstance(rep.get("baseline", {}), dict) else {}
    rb = b.get("risk_budget", {}) if isinstance(b.get("risk_budget", {}), dict) else {}
    pf = b.get("profitability", {}) if isinstance(b.get("profitability", {}), dict) else {}
    worst = rep.get("worst_case", {}) if isinstance(rep.get("worst_case", {}), dict) else {}
    lines = [
        "# Capacity Sensitivity Summary",
        "",
        f"- ts_ms: {rep.get('ts_ms')}",
        f"- status: {rep.get('status')}",
        "",
        "## Baseline",
        f"- effective_cost_floor_bps: {b.get('effective_cost_floor_bps')}",
        f"- current_total_notional: {rb.get('current_total_notional')}",
        f"- max_total_notional: {rb.get('max_total_notional')}",
        f"- net_edge_bps_per_day_proxy: {pf.get('net_edge_bps_per_day_proxy')}",
        "",
        "## Worst Case",
        f"- target_notional: {worst.get('target_notional')}",
        f"- scale_mult: {worst.get('scale_mult')}",
        f"- predicted_cost_floor_bps: {worst.get('predicted_floor_bps')}",
        f"- predicted_size_mult: {worst.get('predicted_size_mult')}",
        "",
        "## Reasons",
        *([f"- {x}" for x in (rep.get("reasons") or [])] or ["- (none)"]),
        "",
        "## Warnings",
        *([f"- {x}" for x in (rep.get("warnings") or [])] or ["- (none)"]),
        "",
        "## Suggested Actions",
        *([f"- {a.get('action')}: {a.get('reason')}" for a in (rep.get("suggested_actions") or []) if isinstance(a, dict)] or ["- (none)"]),
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/capacity_sensitivity_policy.json")
    ap.add_argument("--write-report", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    out_root = Path(out_dir).resolve()
    if bool(args.write_report):
        _write_json(out_root / "capacity_sensitivity_report.json", rep)
    if bool(args.write_md):
        (out_root / "capacity_sensitivity_summary.md").write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())
