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


def _to_int(x: object, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return int(default)


def _to_float(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


def _age_sec(ts_ms: int | None, *, now_ms: int) -> int | None:
    if ts_ms is None:
        return None
    try:
        return int(max(0, int(now_ms - int(ts_ms)) // 1000))
    except Exception:
        return None


def _expected_bars(*, days: int, interval: str) -> int | None:
    d = max(1, int(days))
    itv = str(interval or "").strip().lower()
    if itv.endswith("h"):
        h = _to_int(itv[:-1], 0)
        if h > 0:
            return int(d * 24 // h)
    if itv.endswith("m"):
        m = _to_int(itv[:-1], 0)
        if m > 0:
            return int(d * 24 * 60 // m)
    if itv.endswith("d"):
        dd = _to_int(itv[:-1], 0)
        if dd > 0:
            return int(d // dd)
    return None


def _best_bars_for_symbol(items: list[dict]) -> int | None:
    best = None
    for x in items:
        if not isinstance(x, dict):
            continue
        b = x.get("bars", None)
        if b is None:
            continue
        try:
            v = int(b)
        except Exception:
            continue
        if best is None or v > int(best):
            best = int(v)
    return int(best) if best is not None else None


def _render_md(rep: dict) -> str:
    lines = [
        "# Data Quality Summary",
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

    now_ms = _now_ms()
    screening_name = str(inputs_cfg.get("strategy_screening_report", "strategy_screening_report.json") or "strategy_screening_report.json")
    screening_path = out_root / screening_name
    screening = _read_json(screening_path)

    ts_src = _to_int(screening.get("ts_ms", None), 0) if screening else None
    ts_src = ts_src if ts_src and ts_src > 0 else None
    age = _age_sec(ts_src, now_ms=now_ms)

    max_age_sec = _to_int(inputs_cfg.get("max_age_sec", 36 * 3600), 36 * 3600)
    min_bars_frac = _to_float(constraints.get("min_expected_bars_frac", 0.85), 0.85) or 0.85
    max_low_bars_frac = _to_float(constraints.get("max_low_bars_frac", 0.4), 0.4) or 0.4
    min_symbols = _to_int(constraints.get("min_symbols", 20), 20)

    syms = screening.get("universe", []) if isinstance(screening.get("universe", []), list) else []
    syms = [str(x).strip() for x in syms if str(x).strip()]
    n_universe = int(len(syms))

    per_symbol = screening.get("per_symbol", {}) if isinstance(screening.get("per_symbol", {}), dict) else {}
    n_scored = int(len([k for k, v in per_symbol.items() if str(k).strip() and isinstance(v, list) and v]))
    coverage = (float(n_scored) / float(n_universe)) if n_universe > 0 else None

    inputs = screening.get("inputs", {}) if isinstance(screening.get("inputs", {}), dict) else {}
    days = _to_int(inputs.get("days", 0), 0) or _to_int(constraints.get("expected_days", 365), 365)
    interval = str(inputs.get("interval", "") or constraints.get("expected_interval", "1h") or "1h")
    exp_bars = _expected_bars(days=days, interval=interval)
    low_thr = int(float(exp_bars) * float(min_bars_frac)) if exp_bars is not None else None

    bars_list: list[int] = []
    low_bars = 0
    for _, items in per_symbol.items():
        if not isinstance(items, list) or not items:
            continue
        b = _best_bars_for_symbol(items)
        if b is None:
            continue
        bars_list.append(int(b))
        if low_thr is not None and int(b) < int(low_thr):
            low_bars += 1

    low_bars_frac = (float(low_bars) / float(len(bars_list))) if bars_list else None

    reasons: list[str] = []
    warnings: list[str] = []

    ok_data = bool(screening) and bool(per_symbol)
    if not ok_data:
        reasons.append("missing_strategy_screening_report_or_per_symbol")
    if age is None:
        warnings.append("strategy_screening_ts_missing")
    elif int(max_age_sec) > 0 and int(age) > int(max_age_sec):
        reasons.append(f"strategy_screening_stale age_sec={int(age)} cap={int(max_age_sec)}")
    if n_scored < int(min_symbols):
        reasons.append(f"symbols_scored={int(n_scored)} need>={int(min_symbols)}")
    if low_bars_frac is not None and float(max_low_bars_frac) >= 0 and float(low_bars_frac) > float(max_low_bars_frac):
        reasons.append(f"low_bars_frac={float(low_bars_frac):.4f} cap={float(max_low_bars_frac):.4f}")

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
        fail_action = str(actions_cfg.get("fail_action", "ENFORCE_ONLY_REDUCE") or "ENFORCE_ONLY_REDUCE").strip().upper()
        if status == "FAIL":
            suggested_actions.append({"action": fail_action, "reason": "data_quality_fail", "guardrails": {"requires_apply": True}})
        if status == "WARN":
            suggested_actions.append({"action": warn_action, "reason": "data_quality_warn"})

    return {
        "schema": "data_quality_report_v1",
        "ts_ms": int(now_ms),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "mode": mode,
        "status": status,
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "inputs": {
            "strategy_screening_report": screening_path.as_posix(),
            "strategy_screening_ts_ms": ts_src,
            "strategy_screening_age_sec": age,
            "max_age_sec": int(max_age_sec),
        },
        "metrics": {
            "universe_size": int(n_universe),
            "symbols_scored": int(n_scored),
            "coverage": coverage,
            "expected_days": int(days),
            "expected_interval": interval,
            "expected_bars": int(exp_bars) if exp_bars is not None else None,
            "low_bars_threshold": int(low_thr) if low_thr is not None else None,
            "low_bars_count": int(low_bars),
            "low_bars_frac": float(low_bars_frac) if low_bars_frac is not None else None,
        },
        "ok": status in {"PASS", "WARN"},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/data_quality_policy.json")
    ap.add_argument("--write-report", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    out_root = Path(out_dir).resolve()
    if bool(args.write_report):
        _write_json(out_root / "data_quality_report.json", rep)
    if bool(args.write_md):
        (out_root / "data_quality_summary.md").write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps({"ok": bool(rep.get("ok", False)), "status": rep.get("status"), "reasons": (rep.get("reasons") or [])[:8]}, ensure_ascii=False))
    if str(rep.get("mode", "")).strip().lower() == "enforce" and str(rep.get("status", "")).strip().upper() == "FAIL":
        raise SystemExit("data_quality FAIL (enforce)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

