from __future__ import annotations

import argparse
import json
import os
import time
from collections import deque
from datetime import datetime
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


def _to_int(x: object, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return int(default)


def _read_jsonl_tail(path: Path, limit: int) -> list[dict]:
    if int(limit) <= 0 or not path.exists():
        return []
    buf: deque[dict] = deque(maxlen=int(limit))
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = str(line).strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                except Exception:
                    continue
                if isinstance(obj, dict):
                    buf.append(obj)
    except Exception:
        return []
    return list(buf)


def _latest_snapshot(out_root: Path, prefer: str, fallback: str) -> tuple[dict, str | None]:
    for name in [prefer, fallback]:
        p = out_root / str(name)
        xs = _read_jsonl_tail(p, limit=5000)
        if xs:
            xs.sort(key=lambda x: _to_int(x.get("ts_ms", 0), 0))
            return xs[-1], p.as_posix()
    return {}, None


def _today_net_income_from_csv(out_root: Path) -> float | None:
    p = out_root / "live_pnl_daily.csv"
    if not p.exists():
        return None
    today = datetime.utcnow().strftime("%Y-%m-%d")
    try:
        rows = _read_text(p).splitlines()
    except Exception:
        return None
    if len(rows) < 2:
        return None
    header = [h.strip() for h in (rows[0] or "").split(",")]
    idx_date = header.index("date") if "date" in header else None
    idx_net = header.index("net_income") if "net_income" in header else None
    if idx_date is None or idx_net is None:
        return None
    last_match = None
    for ln in rows[1:]:
        parts = [x.strip() for x in (ln or "").split(",")]
        if len(parts) <= max(idx_date, idx_net):
            continue
        if parts[idx_date] == today:
            last_match = parts[idx_net]
    return _to_float(last_match, None) if last_match is not None else None


def _load_policy_limits(out_root: Path) -> dict:
    p = str(os.environ.get("RISK_POLICY_PATH", "") or "").strip()
    if p:
        policy = _read_json(Path(p).resolve())
    else:
        policy = _read_json(out_root / "oms_state.json")
        p = str(policy.get("policy_path", "") or "").strip()
        policy = _read_json(Path(p).resolve()) if p else {}
    limits = policy.get("limits", {}) if isinstance(policy.get("limits", {}), dict) else {}
    max_total_notional = _to_float(os.environ.get("MAX_TOTAL_NOTIONAL", None), None)
    if max_total_notional is None:
        max_total_notional = _to_float(limits.get("max_total_notional", None), None)
    max_positions = _to_int(limits.get("max_positions_count", 0) or 0, 0) or None
    max_daily_loss_abs = _to_float(limits.get("max_daily_loss_abs", None), None)
    max_unrealized_loss_abs = _to_float(limits.get("max_unrealized_loss_abs", None), None)
    return {
        "policy_path": p or None,
        "limits": {
            "max_total_notional": max_total_notional,
            "max_positions_count": max_positions,
            "max_daily_loss_abs": max_daily_loss_abs,
            "max_unrealized_loss_abs": max_unrealized_loss_abs,
        },
    }


def build_report(output_dir: str, cfg_path: str) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    mode = str(cfg.get("mode", "observe") or "observe").strip().lower() or "observe"
    inputs_cfg = cfg.get("inputs", {}) if isinstance(cfg.get("inputs", {}), dict) else {}
    limits_cfg = cfg.get("limits", {}) if isinstance(cfg.get("limits", {}), dict) else {}
    actions_cfg = cfg.get("actions", {}) if isinstance(cfg.get("actions", {}), dict) else {}

    snap_prefer = str(inputs_cfg.get("snapshot_prefer", "live_pnl_snapshot.jsonl") or "live_pnl_snapshot.jsonl")
    snap_fallback = str(inputs_cfg.get("snapshot_fallback", "pnl_snapshots.jsonl") or "pnl_snapshots.jsonl")
    snapshot, snapshot_path = _latest_snapshot(out_root, snap_prefer, snap_fallback)

    policy_limits = _load_policy_limits(out_root)
    lim = policy_limits.get("limits", {}) if isinstance(policy_limits.get("limits", {}), dict) else {}

    account = snapshot.get("account", {}) if isinstance(snapshot.get("account", {}), dict) else {}
    income_24h = snapshot.get("income_24h", {}) if isinstance(snapshot.get("income_24h", {}), dict) else {}
    today_income = snapshot.get("today_income", {}) if isinstance(snapshot.get("today_income", {}), dict) else {}

    total_notional = _to_float(account.get("total_notional", None), None)
    positions_count = _to_int(account.get("positions_count", 0) or 0, 0) if account else None
    unreal_pnl = _to_float(account.get("total_unrealized_pnl", None), None)

    funding_24h = _to_float(income_24h.get("funding", None), None)
    funding_cost_bps_24h = None
    if total_notional and total_notional > 0 and funding_24h is not None:
        funding_cost_bps_24h = float(max(0.0, -float(funding_24h)) / float(total_notional) * 10000.0)

    today_net_income = _to_float(today_income.get("net_income", None), None)
    if today_net_income is None:
        today_net_income = _today_net_income_from_csv(out_root)

    max_total_notional = _to_float(lim.get("max_total_notional", None), None)
    util = (float(total_notional) / float(max_total_notional)) if (total_notional is not None and max_total_notional and max_total_notional > 0) else None

    max_util = float(limits_cfg.get("max_total_notional_utilization", 0.95) or 0.95)
    max_funding_cost_bps_24h = float(limits_cfg.get("max_funding_cost_bps_24h", 5.0) or 5.0)
    min_liq_warn_bps = float(limits_cfg.get("min_liquidation_distance_bps_warn", 200.0) or 200.0)
    min_liq_critical_bps = float(limits_cfg.get("min_liquidation_distance_bps_critical", 100.0) or 100.0)
    if min_liq_critical_bps > min_liq_warn_bps:
        min_liq_critical_bps = min_liq_warn_bps

    reasons: list[str] = []
    warnings: list[str] = []

    if snapshot_path is None:
        reasons.append("missing_snapshot_jsonl")
    if max_total_notional is None:
        warnings.append("missing_max_total_notional_limit")

    if util is not None and util > 1.0:
        reasons.append(f"total_notional_utilization={util:.4f} > 1.0")
    elif util is not None and util >= max_util:
        warnings.append(f"total_notional_utilization={util:.4f} >= {max_util:.4f}")

    max_pos = lim.get("max_positions_count", None)
    if max_pos is not None and positions_count is not None and int(positions_count) > int(max_pos):
        reasons.append(f"positions_count={int(positions_count)} > max_positions_count={int(max_pos)}")

    max_unreal = _to_float(lim.get("max_unrealized_loss_abs", None), None)
    if max_unreal is not None and unreal_pnl is not None and float(unreal_pnl) < -float(max_unreal):
        reasons.append(f"total_unrealized_pnl={unreal_pnl:.2f} < -{max_unreal:.2f}")

    max_daily = _to_float(lim.get("max_daily_loss_abs", None), None)
    if max_daily is not None and today_net_income is not None and float(today_net_income) < -float(max_daily):
        reasons.append(f"today_net_income={today_net_income:.2f} < -{max_daily:.2f}")

    if funding_cost_bps_24h is not None and float(funding_cost_bps_24h) > float(max_funding_cost_bps_24h):
        warnings.append(f"funding_cost_bps_24h={funding_cost_bps_24h:.4f} > {max_funding_cost_bps_24h:.4f}")

    pos_risk = _read_json(out_root / "position_risk_report.json")
    pos_metrics = pos_risk.get("metrics", {}) if isinstance(pos_risk.get("metrics", {}), dict) else {}
    min_liq_dist = _to_float(pos_metrics.get("min_liquidation_distance_bps", None), None)
    if min_liq_dist is None:
        warnings.append("missing_position_risk_report_or_distance")
    else:
        if float(min_liq_dist) < float(min_liq_critical_bps):
            reasons.append(f"min_liquidation_distance_bps={min_liq_dist:.4f} < {min_liq_critical_bps:.4f}")
        elif float(min_liq_dist) < float(min_liq_warn_bps):
            warnings.append(f"min_liquidation_distance_bps={min_liq_dist:.4f} < {min_liq_warn_bps:.4f}")

    conc_path = str(inputs_cfg.get("concentration_budget_report", "concentration_budget_report.json") or "concentration_budget_report.json")
    conc_rep = _read_json(out_root / conc_path)
    conc_status_before = str(conc_rep.get("status", "") or "").strip().upper() if isinstance(conc_rep, dict) else ""
    conc_after_rep = _read_json(out_root / "concentration_budget_after_sizing_report.json")
    conc_status_after = str(conc_after_rep.get("status", "") or "").strip().upper() if isinstance(conc_after_rep, dict) else ""
    sizing_rep = _read_json(out_root / "concentration_sizing_report.json")
    sizing_status = str(sizing_rep.get("status", "") or "").strip().upper() if isinstance(sizing_rep, dict) else ""
    conc_effective = conc_status_after or sizing_status or conc_status_before
    if not conc_status_before and not conc_status_after:
        warnings.append("missing_concentration_budget_report")
    if conc_status_after:
        if conc_status_after == "FAIL":
            reasons.append("concentration_budget_after_sizing_fail")
        elif conc_status_after == "WARN":
            warnings.append("concentration_budget_after_sizing_warn")
        if conc_status_before == "FAIL" and conc_status_after == "PASS":
            warnings.append("concentration_budget_fixed_by_sizing")
    elif sizing_status:
        if sizing_status == "FAIL":
            reasons.append("concentration_sizing_fail")
        elif sizing_status == "WARN":
            warnings.append("concentration_sizing_warn")
    else:
        if conc_status_before == "FAIL":
            reasons.append("concentration_budget_fail")
        elif conc_status_before == "WARN":
            warnings.append("concentration_budget_warn")

    status = "PASS"
    if reasons:
        status = "FAIL"
    elif warnings:
        status = "WARN"

    suggested_actions: list[dict] = []
    warn_action = str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
    fail_action = str(actions_cfg.get("fail_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
    if status == "FAIL":
        suggested_actions.append({"action": fail_action, "reason": "risk_budget_fail"})
        suggested_actions.append({"action": "REDUCE_POSITION_SIZE", "reason": "risk_budget_fail"})
    if status == "WARN":
        suggested_actions.append({"action": warn_action, "reason": "risk_budget_warn"})

    if mode == "observe" and status == "FAIL":
        status = "WARN"

    return {
        "schema": "risk_budget_report_v1",
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "mode": mode,
        "status": status,
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "inputs": {"snapshot_path": snapshot_path, "risk_policy": policy_limits.get("policy_path")},
        "limits": {
            "max_total_notional": max_total_notional,
            "max_total_notional_utilization": max_util,
            "max_positions_count": lim.get("max_positions_count"),
            "max_unrealized_loss_abs": lim.get("max_unrealized_loss_abs"),
            "max_daily_loss_abs": lim.get("max_daily_loss_abs"),
            "max_funding_cost_bps_24h": max_funding_cost_bps_24h,
            "min_liquidation_distance_bps_warn": min_liq_warn_bps,
            "min_liquidation_distance_bps_critical": min_liq_critical_bps,
        },
        "metrics": {
            "total_notional": total_notional,
            "positions_count": positions_count,
            "total_unrealized_pnl": unreal_pnl,
            "total_notional_utilization": util,
            "funding_24h": funding_24h,
            "funding_cost_bps_24h": funding_cost_bps_24h,
            "today_net_income": today_net_income,
            "min_liquidation_distance_bps": min_liq_dist,
            "concentration_budget_status": conc_status_before if conc_status_before else None,
            "concentration_budget_after_sizing_status": conc_status_after if conc_status_after else None,
            "concentration_sizing_status": sizing_status if sizing_status else None,
            "concentration_status_effective": conc_effective if conc_effective else None,
        },
        "limitations": [
            "This is an aggregate budget check; it does not compute per-symbol concentration or liquidation distance.",
            "Funding is computed from income events/snapshots; it is a cost proxy, not funding rate.",
            "Liquidation distance is sourced from position_risk_report.json when available.",
            "Concentration is sourced from concentration_budget_report.json and/or concentration_budget_after_sizing_report.json when available.",
        ],
        "ok": status in {"PASS", "WARN"},
    }


def _render_md(rep: dict) -> str:
    lines = [
        "# Risk Budget Summary",
        "",
        f"- ts_ms: {rep.get('ts_ms')}",
        f"- status: {rep.get('status')}",
        "",
        "## Reasons",
        *([f"- {x}" for x in (rep.get('reasons') or [])] or ["- (none)"]),
        "",
        "## Warnings",
        *([f"- {x}" for x in (rep.get('warnings') or [])] or ["- (none)"]),
        "",
        "## Suggested Actions",
        *([f"- {a.get('action')}: {a.get('reason')}" for a in (rep.get("suggested_actions") or []) if isinstance(a, dict)] or ["- (none)"]),
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/risk_budget_policy.json")
    ap.add_argument("--write-report", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    out_root = Path(out_dir).resolve()
    if bool(args.write_report):
        _write_json(out_root / "risk_budget_report.json", rep)
    if bool(args.write_md):
        (out_root / "risk_budget_summary.md").write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())
