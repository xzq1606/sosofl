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


def _quantile(xs: list[float], q: float) -> float | None:
    ys = sorted([float(x) for x in xs if x is not None and float(x) == float(x)])
    if not ys:
        return None
    q = max(0.0, min(1.0, float(q)))
    if len(ys) == 1:
        return float(ys[0])
    pos = (len(ys) - 1) * q
    lo = int(pos)
    hi = min(len(ys) - 1, lo + 1)
    if hi == lo:
        return float(ys[lo])
    w = float(pos - lo)
    return float(ys[lo] * (1.0 - w) + ys[hi] * w)


def _median(xs: list[float]) -> float | None:
    return _quantile(xs, 0.5)


def _render_md(rep: dict) -> str:
    lines = [
        "# Research Guardrails Summary",
        "",
        f"- ts_ms: {rep.get('ts_ms')}",
        f"- status: {rep.get('status')}",
        "",
        "## Why",
        *([f"- {x}" for x in (rep.get("reasons") or [])] or ["- (none)"]),
        "",
        "## Suggested Actions",
        *([f"- {a.get('action')}: {a.get('reason')}" for a in (rep.get("suggested_actions") or []) if isinstance(a, dict)] or ["- (none)"]),
        "",
    ]
    return "\n".join(lines)


def build_report(output_dir: str, cfg_path: str) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    mode = str(cfg.get("mode", "observe") or "observe").strip().lower() or "observe"
    inputs_cfg = cfg.get("inputs", {}) if isinstance(cfg.get("inputs", {}), dict) else {}
    constraints = cfg.get("constraints", {}) if isinstance(cfg.get("constraints", {}), dict) else {}
    actions_cfg = cfg.get("actions", {}) if isinstance(cfg.get("actions", {}), dict) else {}

    screening_name = str(inputs_cfg.get("strategy_screening_report", "strategy_screening_report.json") or "strategy_screening_report.json")
    screening_path = out_root / screening_name
    screening = _read_json(screening_path)
    global_top = screening.get("global_top", []) if isinstance(screening.get("global_top", []), list) else []
    best = global_top[0] if global_top and isinstance(global_top[0], dict) else {}

    sharpe_best = _to_float(best.get("sharpe_avg", None), None)
    ann_best = _to_float(best.get("ann_log_return", None), None)
    ann_std_best = _to_float(best.get("ann_log_return_std", None), None)
    symbols_best = int(best.get("symbols", 0) or 0) if str(best.get("symbols", "") or "").strip() else 0
    n_candidates = int(len([x for x in global_top if isinstance(x, dict)]))

    sharpe_series = [_to_float(x.get("sharpe_avg", None), None) for x in global_top if isinstance(x, dict)]
    sharpe_series = [float(x) for x in sharpe_series if x is not None]
    ann_series = [_to_float(x.get("ann_log_return", None), None) for x in global_top if isinstance(x, dict)]
    ann_series = [float(x) for x in ann_series if x is not None]

    sharpe_med = _median(sharpe_series) if sharpe_series else None
    ann_med = _median(ann_series) if ann_series else None
    selection_spread_sharpe = (float(sharpe_best) - float(sharpe_med)) if (sharpe_best is not None and sharpe_med is not None) else None

    stability_ratio = None
    if ann_best is not None and ann_std_best is not None:
        stability_ratio = float(ann_best) / max(1e-12, float(ann_std_best))

    pbo_proxy_simple = None
    if ann_series:
        neg = sum(1 for x in ann_series if float(x) < 0.0)
        pbo_proxy_simple = float(neg) / float(len(ann_series))

    reasons: list[str] = []
    warnings: list[str] = []

    min_symbols_global = int(constraints.get("min_symbols_global", 5) or 5)
    min_sharpe_avg = float(constraints.get("min_sharpe_avg", 0.8) or 0.8)
    max_ann_log_return_std = float(constraints.get("max_ann_log_return_std", 1.2) or 1.2)
    min_stability_ratio = float(constraints.get("min_return_stability_ratio", 0.3) or 0.3)
    max_spread = float(constraints.get("max_selection_spread_sharpe", 1.5) or 1.5)
    spread_min_candidates = int(constraints.get("selection_spread_min_candidates", 50) or 50)
    pbo_min_candidates = int(constraints.get("pbo_proxy_min_candidates", 100) or 100)
    pbo_proxy_max = float(constraints.get("pbo_proxy_max", 0.6) or 0.6)
    pbo_proxy_enforce = bool(constraints.get("pbo_proxy_enforce", False))

    ok_data = bool(screening) and bool(global_top)
    if not ok_data:
        reasons.append("missing_strategy_screening_report_or_global_top")
    else:
        if symbols_best and symbols_best < min_symbols_global:
            reasons.append(f"symbols_best={symbols_best} need>={min_symbols_global}")
        if sharpe_best is not None and sharpe_best < min_sharpe_avg:
            reasons.append(f"sharpe_avg_best={sharpe_best:.4f} need>={min_sharpe_avg:.4f}")
        if ann_std_best is not None and ann_std_best > max_ann_log_return_std:
            reasons.append(f"ann_log_return_std_best={ann_std_best:.4f} cap={max_ann_log_return_std:.4f}")
        if stability_ratio is not None and stability_ratio < min_stability_ratio:
            reasons.append(f"return_stability_ratio={stability_ratio:.4f} need>={min_stability_ratio:.4f}")
        if selection_spread_sharpe is not None and n_candidates >= spread_min_candidates and selection_spread_sharpe > max_spread:
            warnings.append(f"selection_spread_sharpe={selection_spread_sharpe:.4f} cap={max_spread:.4f} n_candidates={n_candidates}")
        if pbo_proxy_simple is not None and n_candidates >= pbo_min_candidates and pbo_proxy_simple > pbo_proxy_max:
            msg = f"pbo_proxy_simple={pbo_proxy_simple:.4f} cap={pbo_proxy_max:.4f} n_candidates={n_candidates}"
            if mode == "enforce" and pbo_proxy_enforce:
                reasons.append(msg)
            else:
                warnings.append(msg)

    status = "PASS"
    if reasons:
        status = "FAIL"
    elif warnings:
        status = "WARN"

    if mode == "observe" and status == "FAIL":
        status = "WARN"
        warnings = [*warnings, *reasons]
        reasons = ["observe_mode_downgraded_fail_to_warn"]

    suggested_actions: list[dict] = []
    if mode != "observe":
        warn_action = str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
        fail_action = str(actions_cfg.get("fail_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
        if status == "FAIL":
            suggested_actions.append({"action": fail_action, "reason": "research_guardrails_fail"})
        if status == "WARN":
            suggested_actions.append({"action": warn_action, "reason": "research_guardrails_warn"})

    return {
        "schema": "research_guardrails_report_v1",
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "mode": mode,
        "ok_data": bool(ok_data),
        "status": status,
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "inputs": {
            "strategy_screening_report": screening_path.as_posix(),
        },
        "metrics": {
            "n_candidates": n_candidates,
            "symbols_best": symbols_best,
            "sharpe_avg_best": sharpe_best,
            "sharpe_avg_median": sharpe_med,
            "ann_log_return_best": ann_best,
            "ann_log_return_median": ann_med,
            "ann_log_return_std_best": ann_std_best,
            "return_stability_ratio": stability_ratio,
            "selection_spread_sharpe": selection_spread_sharpe,
            "pbo_proxy_simple": pbo_proxy_simple,
            "pbo_proxy_status": "OK" if (pbo_proxy_simple is not None and n_candidates >= pbo_min_candidates) else "SKIP",
            "pbo_proxy_min_candidates": pbo_min_candidates,
            "pbo_proxy_max": pbo_proxy_max,
        },
        "limitations": [
            "This report is a proxy guardrail; it does not implement formal DSR/PSR/PBO.",
            "selection_spread_sharpe is sensitive to the candidate search space and scoring policy.",
        ],
        "ok": status in {"PASS", "WARN"},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/research_guardrails_policy.json")
    ap.add_argument("--write-report", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    out_root = Path(out_dir).resolve()
    if bool(args.write_report):
        _write_json(out_root / "research_guardrails_report.json", rep)
    if bool(args.write_md):
        (out_root / "research_guardrails_summary.md").write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())
