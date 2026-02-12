from __future__ import annotations

import argparse
import json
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


def _pick_total_cost_from_cost_deviation_report(rep: dict) -> float | None:
    if not isinstance(rep, dict) or not rep:
        return None
    obs = rep.get("observed", {}) if isinstance(rep.get("observed", {}), dict) else {}
    fee = _to_float(obs.get("fee_bps", None), None)
    slip = _to_float(obs.get("adverse_slippage_bps_mean", None), None)
    if fee is None and slip is None:
        return None
    return float((fee or 0.0) + (slip or 0.0))


def _pick_total_cost_from_redline(rep: dict) -> dict:
    if not isinstance(rep, dict) or not rep:
        return {"days": None, "median": None, "p90": None}
    stats = rep.get("stats", {}) if isinstance(rep.get("stats", {}), dict) else {}
    total = stats.get("total_cost_bps", {}) if isinstance(stats.get("total_cost_bps", {}), dict) else {}
    return {
        "days": stats.get("days"),
        "median": total.get("median"),
        "p90": total.get("p90"),
    }


def _suggested_actions(
    *,
    cost_redline_ok: bool | None,
    execq_redline_ok: bool | None,
    floor_bps: float | None,
    warn_bps: float,
    critical_bps: float,
) -> list[dict]:
    out: list[dict] = []
    if cost_redline_ok is False:
        out.append({"action": "HOLD_UPGRADE", "reason": "cost_deviation_redline_no_go"})
    if execq_redline_ok is False:
        out.append({"action": "HOLD_UPGRADE", "reason": "exec_quality_redline_no_go"})
    if floor_bps is None:
        out.append({"action": "HOLD_UPGRADE", "reason": "missing_effective_cost_floor"})
        return out
    if float(floor_bps) >= float(critical_bps):
        out.append({"action": "DO_NOT_UPGRADE", "reason": f"effective_cost_floor_bps={floor_bps} >= {critical_bps}"})
        out.append({"action": "REDUCE_TURNOVER", "reason": "cost_floor_critical"})
        out.append({"action": "REDUCE_POSITION_SIZE", "reason": "cost_floor_critical"})
        return out
    if float(floor_bps) >= float(warn_bps):
        out.append({"action": "HOLD_UPGRADE", "reason": f"effective_cost_floor_bps={floor_bps} >= {warn_bps}"})
        out.append({"action": "REDUCE_TURNOVER", "reason": "cost_floor_warn"})
    return out


def compute_size_mult(
    *,
    effective_cost_floor_bps: float | None,
    warn_bps: float,
    critical_bps: float,
    min_mult: float = 0.25,
) -> float | None:
    if effective_cost_floor_bps is None:
        return None
    try:
        floor = float(effective_cost_floor_bps)
    except Exception:
        return None
    if float(min_mult) <= 0:
        min_mult = 0.01
    if float(min_mult) > 1:
        min_mult = 1.0
    warn = float(warn_bps)
    critical = float(critical_bps)
    if critical <= warn:
        return float(min_mult) if floor >= critical else 1.0
    if floor <= warn:
        return 1.0
    if floor >= critical:
        return float(min_mult)
    ratio = (floor - warn) / (critical - warn)
    ratio = max(0.0, min(1.0, float(ratio)))
    return float(1.0 - ratio * (1.0 - float(min_mult)))


def build_report(output_dir: str, *, cost_redline_cfg: str, execq_redline_cfg: str) -> dict:
    out_root = Path(str(output_dir)).resolve()
    now_ms = _now_ms()

    warn_bps = _to_float(os.environ.get("EFFECTIVE_COST_FLOOR_WARN_BPS", "8.0"), 8.0) or 8.0
    critical_bps = _to_float(os.environ.get("EFFECTIVE_COST_FLOOR_CRITICAL_BPS", "12.0"), 12.0) or 12.0
    min_mult = _to_float(os.environ.get("EFFECTIVE_COST_FLOOR_SIZING_MIN_MULT", "0.25"), 0.25) or 0.25

    latest_cost = _read_json(out_root / "cost_deviation_report.json")
    latest_total = _pick_total_cost_from_cost_deviation_report(latest_cost)

    try:
        from tools.cost_deviation_redline_report import build_report as build_cost_redline
    except Exception:
        build_cost_redline = None
    cost_cfg_resolved = Path(str(cost_redline_cfg)).resolve().as_posix()
    existing_cost_redline = _read_json(out_root / "cost_deviation_redline_report.json")
    if isinstance(existing_cost_redline, dict) and existing_cost_redline and str(existing_cost_redline.get("cfg_path", "") or "").strip() == cost_cfg_resolved:
        cost_redline = existing_cost_redline
    else:
        cost_redline = build_cost_redline(str(out_root), str(cost_redline_cfg)) if callable(build_cost_redline) else {}
    cost_redline_total = _pick_total_cost_from_redline(cost_redline)

    try:
        from tools.exec_quality_redline_report import build_report as build_execq_redline
    except Exception:
        build_execq_redline = None
    execq_cfg_resolved = Path(str(execq_redline_cfg)).resolve().as_posix()
    existing_execq_redline = _read_json(out_root / "exec_quality_redline_report.json")
    if isinstance(existing_execq_redline, dict) and existing_execq_redline and str(existing_execq_redline.get("cfg_path", "") or "").strip() == execq_cfg_resolved:
        execq_redline = existing_execq_redline
    else:
        execq_redline = build_execq_redline(str(out_root), str(execq_redline_cfg)) if callable(build_execq_redline) else {}

    floor_candidates = []
    for x in [latest_total, _to_float(cost_redline_total.get("p90"), None), _to_float(cost_redline_total.get("median"), None)]:
        if x is not None and float(x) == float(x):
            floor_candidates.append(float(x))
    floor_bps = max(floor_candidates) if floor_candidates else None

    cost_redline_ok = bool(cost_redline.get("ok", False)) if isinstance(cost_redline, dict) and cost_redline else None
    execq_redline_ok = bool(execq_redline.get("ok", False)) if isinstance(execq_redline, dict) and execq_redline else None

    actions = _suggested_actions(
        cost_redline_ok=cost_redline_ok,
        execq_redline_ok=execq_redline_ok,
        floor_bps=floor_bps,
        warn_bps=float(warn_bps),
        critical_bps=float(critical_bps),
    )
    size_mult = compute_size_mult(
        effective_cost_floor_bps=floor_bps,
        warn_bps=float(warn_bps),
        critical_bps=float(critical_bps),
        min_mult=float(min_mult),
    )

    return {
        "schema": "effective_cost_floor_report_v1",
        "ts_ms": now_ms,
        "output_dir": out_root.as_posix(),
        "thresholds": {"warn_bps": float(warn_bps), "critical_bps": float(critical_bps)},
        "inputs": {"cost_redline_cfg": cost_cfg_resolved, "execq_redline_cfg": execq_cfg_resolved},
        "sources": {
            "cost_deviation_report": {"path": (out_root / "cost_deviation_report.json").as_posix(), "ts_ms": latest_cost.get("ts_ms"), "age_sec": _age_sec(_to_float(latest_cost.get("ts_ms"), None))},
            "cost_deviation_redline_report": {"ok": cost_redline_ok, "path": (out_root / "cost_deviation_redline_report.json").as_posix()},
            "exec_quality_redline_report": {"ok": execq_redline_ok, "path": (out_root / "exec_quality_redline_report.json").as_posix()},
        },
        "cost": {
            "latest_total_cost_bps": float(latest_total) if latest_total is not None else None,
            "redline": cost_redline_total,
        },
        "exec_quality_redline": {
            "stats": (execq_redline.get("stats") if isinstance(execq_redline, dict) else None),
            "failed": (execq_redline.get("failed") if isinstance(execq_redline, dict) else None),
        },
        "effective_cost_floor_bps": float(floor_bps) if floor_bps is not None else None,
        "sizing": {"min_mult": float(min_mult), "size_mult": float(size_mult) if size_mult is not None else None},
        "suggested_actions": actions,
        "ok": bool(floor_bps is not None),
    }


def _render_md(rep: dict) -> str:
    lines = [
        "# Effective Cost Floor Summary",
        "",
        f"- ts_ms: {rep.get('ts_ms')}",
        f"- effective_cost_floor_bps: {rep.get('effective_cost_floor_bps')}",
        "",
        "## Suggested Actions",
    ]
    actions = rep.get("suggested_actions", []) if isinstance(rep.get("suggested_actions", []), list) else []
    if actions:
        for a in actions[:20]:
            if isinstance(a, dict):
                lines.append(f"- {a.get('action')}: {a.get('reason')}")
            else:
                lines.append(f"- {a}")
    else:
        lines.append("- (none)")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cost-redline-cfg", default="configs/cost_deviation_redline_policy_live.json")
    ap.add_argument("--execq-redline-cfg", default="configs/exec_quality_redline_policy_live.json")
    ap.add_argument("--write-report", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(out_dir).resolve()
    rep = build_report(out_dir, cost_redline_cfg=str(args.cost_redline_cfg), execq_redline_cfg=str(args.execq_redline_cfg))

    if bool(args.write_report):
        _write_json(out_root / "effective_cost_floor_report.json", rep)
    if bool(args.write_md):
        (out_root / "effective_cost_floor_summary.md").write_text(_render_md(rep), encoding="utf-8")

    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())
