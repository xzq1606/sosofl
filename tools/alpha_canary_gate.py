from __future__ import annotations

import argparse
import csv
import json
import os
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _load_cfg(path: str) -> dict:
    p = Path(str(path)).resolve()
    return _read_json(p) if p.exists() else {}


def _list_acceptance_runs(out_root: Path) -> list[Path]:
    base = out_root / "acceptance_runs"
    if not base.exists():
        return []
    dirs = [p for p in base.iterdir() if p.is_dir()]
    dirs.sort(key=lambda p: p.name, reverse=True)
    return dirs


def _gate_ok(rep: dict) -> bool:
    if not isinstance(rep, dict):
        return False
    if not bool(rep.get("ok", False)):
        return False
    failed = rep.get("failed", [])
    return not (isinstance(failed, list) and len(failed) > 0)


def _read_plan_weights(path: Path) -> list[float]:
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
            rd = csv.DictReader(f)
            out: list[float] = []
            for r in rd:
                try:
                    out.append(float((r or {}).get("Weight", 0.0) or 0.0))
                except Exception:
                    out.append(0.0)
            return out
    except Exception:
        return []


def _find_latest_execution_plan(out_root: Path) -> Path | None:
    p_latest = out_root / "execution_plan_latest.txt"
    if p_latest.exists():
        s = str(p_latest.read_text(encoding="utf-8", errors="ignore") or "").strip()
        if s:
            p = out_root / f"execution_plan_{s}.csv"
            if p.exists():
                return p
    cands = sorted(out_root.glob("execution_plan_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    return cands[0] if cands else None


def _hhi(weights: list[float]) -> float:
    ws = [max(0.0, float(w)) for w in weights]
    s = float(sum(ws))
    if s <= 0:
        return 0.0
    ns = [float(w) / s for w in ws]
    return float(sum(float(w) ** 2 for w in ns))


def build_report(output_dir: str, cfg_path: str = "configs/alpha_canary_gate_policy.json") -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _load_cfg(cfg_path)
    gate_runs_lookback = int(cfg.get("gate_runs_lookback", 4) or 4)
    max_top1_weight = float(cfg.get("max_top1_weight", 0.5) or 0.5)
    max_hhi = float(cfg.get("max_hhi", 0.35) or 0.35)
    require_freeze_false = bool(cfg.get("require_freeze_false", True))
    require_plan_published = bool(cfg.get("require_plan_published", True))
    require_execute_confirmed = bool(cfg.get("require_execute_confirmed", True))
    require_pause_entries_false = bool(cfg.get("require_pause_entries_false", True))

    reasons: list[str] = []

    eb = _read_json(out_root / "error_budget_report.json")
    if require_freeze_false and bool(eb.get("freeze_change", False)):
        reasons.append("freeze_change=true")

    pub = _read_json(out_root / "plan_publish_report.json")
    if require_plan_published:
        published = (pub.get("published", {}) if isinstance(pub.get("published", {}), dict) else {}) or {}
        if not bool(published) or not bool(published.get("active_execution_plan", "")):
            reasons.append("plan_not_published")

    if require_execute_confirmed:
        ex = _read_json(out_root / "execute_plan_result.json")
        if not ex:
            reasons.append("missing_execute_plan_result")
        else:
            if bool(ex.get("dry_run", True)):
                reasons.append("execute_plan_dry_run_true")

    if require_pause_entries_false:
        hc = _read_json(out_root / "healthcheck.json")
        if hc and bool(hc.get("pause_entries", False)):
            reasons.append("pause_entries=true")

    plan_path = _find_latest_execution_plan(out_root)
    weights = _read_plan_weights(plan_path) if plan_path is not None else []
    top1 = max(weights) if weights else 0.0
    hh = _hhi(weights)
    if float(top1) > float(max_top1_weight) + 1e-12:
        reasons.append(f"top1_weight={float(top1):.3f} cap={float(max_top1_weight):.3f}")
    if float(hh) > float(max_hhi) + 1e-12:
        reasons.append(f"hhi={float(hh):.3f} cap={float(max_hhi):.3f}")

    runs = _list_acceptance_runs(out_root)
    checked: list[dict] = []
    ok_n = 0
    for d in runs:
        rep = _read_json(d / "production_gate_report.json")
        if not rep:
            continue
        checked.append({"run_id": d.name, "ok": bool(_gate_ok(rep)), "profile": rep.get("profile"), "failed": rep.get("failed")})
        if _gate_ok(rep):
            ok_n += 1
        if len(checked) >= max(1, gate_runs_lookback):
            break
    if len(checked) < max(1, gate_runs_lookback):
        reasons.append("insufficient_gate_runs")
    elif ok_n < max(1, gate_runs_lookback):
        reasons.append(f"gate_not_all_go ok={ok_n}/{gate_runs_lookback}")

    return {
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "ok": len(reasons) == 0,
        "reasons": reasons,
        "inputs": {
            "gate_runs_lookback": int(gate_runs_lookback),
            "max_top1_weight": float(max_top1_weight),
            "max_hhi": float(max_hhi),
            "require_freeze_false": bool(require_freeze_false),
            "require_plan_published": bool(require_plan_published),
            "require_execute_confirmed": bool(require_execute_confirmed),
            "require_pause_entries_false": bool(require_pause_entries_false),
        },
        "error_budget": {"present": bool(eb), "freeze_change": eb.get("freeze_change"), "freeze_reasons": eb.get("freeze_reasons"), "ts_ms": eb.get("ts_ms")},
        "plan": {"path": plan_path.as_posix() if plan_path is not None else None, "symbols": len(weights), "top1_weight": float(top1), "hhi": float(hh)},
        "gate_runs": checked,
        "plan_publish": {"present": bool(pub), "strategy": pub.get("strategy"), "ts_ms": pub.get("ts_ms"), "published": pub.get("published")},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/alpha_canary_gate_policy.json")
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args()

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out, str(args.cfg))
    if bool(args.write_report):
        p = Path(out) / "alpha_canary_gate_report.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"WROTE {p.as_posix()}")
    else:
        print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())

