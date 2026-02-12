from __future__ import annotations

from typing import Any

DECISION_BUNDLE_SCHEMA = "phase_e_decision_bundle_v1"
DECISION_BUNDLE_SCHEMA_VERSION = 2
DECISION_BUNDLE_SIGNALS_VERSION = 3
DECISION_BUNDLE_ACTIONS_VERSION = 1

SIGNAL_CATEGORIES: dict[str, set[str]] = {
    "reconciliation": {"OK", "RECON_FAIL", "BINANCE_PRIVATE_PROBE_UNREADABLE", "RECON_PROBE_KIND=", "UNKNOWN", "MISSING"},
    "health": {"OK", "PAUSED", "STALE", "MISSING_TS", "UNKNOWN"},
    "only_reduce": {"OK", "TRIGGERED_RECENTLY", "TRIGGERED_STALE", "UNKNOWN", "MISSING"},
    "execute_plan": {"OK", "MISSING", "TS_MISSING", "DRY_RUN", "TOO_OLD", "UNKNOWN"},
    "exec_quality": {"OK", "REGRESSION", "LOW_SAMPLE", "UNKNOWN", "MISSING"},
    "cost_deviation": {"OK", "REGRESSION", "LOW_SAMPLE", "UNKNOWN", "MISSING"},
    "error_budget": {"OK", "FREEZE", "UNKNOWN", "MISSING"},
    "profitability": {"OK", "REGRESSION", "LOW_SAMPLE", "FUNDING_RISK", "UNKNOWN", "MISSING"},
    "squeeze_risk": {"OK", "CAUTION", "HIGH_RISK", "UNKNOWN", "MISSING"},
    "tail_risk": {"OK", "CAUTION", "HIGH_RISK", "LOW_SAMPLE", "UNKNOWN", "MISSING"},
    "shadow_cc": {"OK", "CAUTION", "DIVERGENCE", "UNKNOWN", "MISSING"},
    "research_stat": {"OK", "WARN", "FAIL", "UNKNOWN", "MISSING"},
    "capacity": {"OK", "WARN", "FAIL", "UNKNOWN", "MISSING"},
}

REQUIRED_SIGNAL_KEYS: tuple[str, ...] = ("ok", "category", "hint", "blockers")

SIGNAL_DEFAULT_CAP_AGE_SEC: dict[str, int | None] = {
    "reconciliation": 6 * 3600,
    "health": 15 * 60,
    "only_reduce": 6 * 3600,
    "execute_plan": 3 * 3600,
    "exec_quality": 36 * 3600,
    "cost_deviation": 36 * 3600,
    "error_budget": 3600,
    "profitability": 36 * 3600,
    "squeeze_risk": 6 * 3600,
    "tail_risk": 6 * 3600,
    "shadow_cc": 6 * 3600,
    "research_stat": 36 * 3600,
    "capacity": 36 * 3600,
}

SIGNAL_REGISTRY: dict[str, dict[str, Any]] = {
    "reconciliation": {"freshness_required": False, "primary_refs": ["reconciliation_report"]},
    "health": {"freshness_required": True, "primary_refs": ["healthcheck"]},
    "only_reduce": {"freshness_required": False, "primary_refs": ["risk_events"]},
    "execute_plan": {"freshness_required": True, "primary_refs": ["execute_plan_result"]},
    "exec_quality": {"freshness_required": True, "primary_refs": ["exec_quality_redline_report"]},
    "cost_deviation": {"freshness_required": True, "primary_refs": ["cost_deviation_redline_report"]},
    "error_budget": {"freshness_required": True, "primary_refs": ["error_budget_report"]},
    "profitability": {"freshness_required": True, "primary_refs": ["m14_profitability_report"]},
    "squeeze_risk": {"freshness_required": True, "primary_refs": ["pump_fade_gate_report"]},
    "tail_risk": {"freshness_required": True, "primary_refs": ["tail_risk_gate_report"]},
    "shadow_cc": {"freshness_required": True, "primary_refs": ["shadow_cc_latest", "shadow_cc_gate_report"]},
    "research_stat": {"freshness_required": True, "primary_refs": ["research_stat_gate_report"]},
    "capacity": {"freshness_required": True, "primary_refs": ["capacity_sensitivity_report"]},
}

ACTION_DEFAULTS: dict[str, dict[str, Any]] = {
    "ENFORCE_ONLY_REDUCE": {"priority": 100, "guardrails": {"requires_apply": True, "requires_gate_go": False}},
    "RESTART_EXECUTOR_LOOP": {"priority": 90, "guardrails": {"requires_apply": False, "requires_gate_go": False}},
    "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO": {"priority": 90, "guardrails": {"requires_apply": False, "requires_gate_go": True}},
    "FIX_RECONCILIATION": {"priority": 95, "guardrails": {"requires_apply": False, "requires_gate_go": False}},
    "CONFIRM_EXECUTION_PLAN": {"priority": 80, "guardrails": {"requires_apply": True, "requires_gate_go": False}},
    "FIX_EXECUTION_PLAN_PIPELINE": {"priority": 80, "guardrails": {"requires_apply": True, "requires_gate_go": False}},
    "FIX_EXECUTION_PLAN": {"priority": 80, "guardrails": {"requires_apply": True, "requires_gate_go": False}},
    "EXTEND_SOAK": {"priority": 20, "guardrails": {"requires_apply": False, "requires_gate_go": False}},
    "DOWNGRADE_PROFILE": {"priority": 60, "guardrails": {"requires_apply": True, "requires_gate_go": False}},
    "DISABLE_ENHANCEMENT": {"priority": 60, "guardrails": {"requires_apply": True, "requires_gate_go": False}},
    "FREEZE_CHANGES": {"priority": 95, "guardrails": {"requires_apply": False, "requires_gate_go": False}},
    "HOLD_UPGRADE": {"priority": 10, "guardrails": {"requires_apply": False, "requires_gate_go": False}},
    "DO_NOT_UPGRADE": {"priority": 10, "guardrails": {"requires_apply": False, "requires_gate_go": False}},
    "CONTINUE_SOAK": {"priority": 5, "guardrails": {"requires_apply": False, "requires_gate_go": False}},
    "INVESTIGATE_PRODUCTION_GATE": {"priority": 20, "guardrails": {"requires_apply": False, "requires_gate_go": False}},
    "REDUCE_POSITION_SIZE": {"priority": 60, "guardrails": {"requires_apply": True, "requires_gate_go": False}},
    "PROMOTE_CHALLENGER": {"priority": 50, "guardrails": {"requires_apply": True, "requires_gate_go": False}},
}


def _to_bool(v: Any) -> bool | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    s = str(v).strip().lower()
    if not s:
        return None
    if s in {"1", "true", "yes", "y", "on"}:
        return True
    if s in {"0", "false", "no", "n", "off"}:
        return False
    return None


def normalize_action(a: dict) -> dict:
    if not isinstance(a, dict):
        return {}
    action = str(a.get("action", "") or "").strip()
    reason = str(a.get("reason", "") or "").strip()
    if not action or not reason:
        return {}

    d = ACTION_DEFAULTS.get(action, {})
    prio = a.get("priority", None)
    if prio is None:
        prio = d.get("priority", 0)
    try:
        prio_int = int(prio)
    except Exception:
        prio_int = int(d.get("priority", 0) or 0)

    detail_raw = a.get("detail", [])
    detail = [str(x) for x in (detail_raw or []) if str(x).strip()] if isinstance(detail_raw, list) else []
    ref = str(a.get("ref", "") or "").strip() or ""

    g = a.get("guardrails", {}) if isinstance(a.get("guardrails", {}), dict) else {}
    gd = d.get("guardrails", {}) if isinstance(d.get("guardrails", {}), dict) else {}
    requires_apply = _to_bool(g.get("requires_apply", None))
    requires_gate_go = _to_bool(g.get("requires_gate_go", None))
    if requires_apply is None:
        requires_apply = _to_bool(gd.get("requires_apply", None))
    if requires_gate_go is None:
        requires_gate_go = _to_bool(gd.get("requires_gate_go", None))
    guardrails = {"requires_apply": bool(requires_apply), "requires_gate_go": bool(requires_gate_go)}

    out = {"action": action, "reason": reason, "priority": prio_int, "detail": detail, "ref": ref, "guardrails": guardrails}
    return out


def merge_actions(actions: list[dict]) -> list[dict]:
    merged: dict[tuple[str, str], dict] = {}
    order: list[tuple[str, str]] = []
    for a in actions or []:
        if not isinstance(a, dict):
            continue
        na = normalize_action(a)
        if not na:
            continue
        key = (str(na.get("action", "") or ""), str(na.get("reason", "") or ""))
        if key not in merged:
            merged[key] = na
            order.append(key)
            continue
        cur = merged[key]
        cur["priority"] = max(int(cur.get("priority", 0) or 0), int(na.get("priority", 0) or 0))
        cur_detail = cur.get("detail", []) if isinstance(cur.get("detail", []), list) else []
        add_detail = na.get("detail", []) if isinstance(na.get("detail", []), list) else []
        for x in add_detail:
            if x not in cur_detail:
                cur_detail.append(x)
        cur["detail"] = cur_detail[:24]
        if not str(cur.get("ref", "") or "").strip():
            cur["ref"] = na.get("ref", "")
        g1 = cur.get("guardrails", {}) if isinstance(cur.get("guardrails", {}), dict) else {}
        g2 = na.get("guardrails", {}) if isinstance(na.get("guardrails", {}), dict) else {}
        cur["guardrails"] = {
            "requires_apply": bool(g1.get("requires_apply", False) or g2.get("requires_apply", False)),
            "requires_gate_go": bool(g1.get("requires_gate_go", False) or g2.get("requires_gate_go", False)),
        }
        merged[key] = cur

    out = [merged[k] for k in order if k in merged]
    out.sort(key=lambda x: (-int(x.get("priority", 0) or 0), str(x.get("action", "")), str(x.get("reason", ""))))
    return out
