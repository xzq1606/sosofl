from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _safe_float(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


def build_report(output_dir: str, cfg_path: str) -> dict:
    out_dir = Path(str(output_dir or "reports")).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    window_hours = float(cfg.get("window_hours", 24.0) or 24.0)
    gate_lookback = int(cfg.get("gate_lookback", 20) or 20)
    min_consec_go = int(cfg.get("min_consecutive_production_gate_go", 0) or 0)
    max_halt = int(cfg.get("max_halt_count", 0) or 0)
    max_only_reduce = int(cfg.get("max_only_reduce_count", 0) or 0)
    max_unreal_bps = _safe_float(cfg.get("max_worst_unrealized_drawdown_bps", None), None)
    max_total_cost_p90 = _safe_float(cfg.get("max_total_cost_bps_p90", None), None)
    max_funding_loss_bps = _safe_float(cfg.get("max_funding_loss_bps_of_cap", None), None)

    try:
        from tools.roi_baseline_report import build_report as build_roi
    except Exception:
        from roi_baseline_report import build_report as build_roi

    roi = build_roi(str(out_dir), gate_lookback=int(gate_lookback), window_hours=float(window_hours))

    reasons: list[str] = []
    ok = True

    gate = roi.get("gate", {}) if isinstance(roi.get("gate", {}), dict) else {}
    consec = int(gate.get("consecutive_go", 0) or 0)
    if min_consec_go > 0 and consec < min_consec_go:
        ok = False
        reasons.append(f"consecutive_gate_go={consec} need>={min_consec_go}")

    risk = roi.get("risk_events", {}) if isinstance(roi.get("risk_events", {}), dict) else {}
    halt = int(risk.get("halt_count", 0) or 0)
    only_reduce = int(risk.get("only_reduce_count", 0) or 0)
    if max_halt >= 0 and halt > max_halt:
        ok = False
        reasons.append(f"halt_count={halt} cap={max_halt}")
    if max_only_reduce >= 0 and only_reduce > max_only_reduce:
        ok = False
        reasons.append(f"only_reduce_count={only_reduce} cap={max_only_reduce}")

    pnl = roi.get("pnl_exposure", {}) if isinstance(roi.get("pnl_exposure", {}), dict) else {}
    worst_unreal_bps = _safe_float(pnl.get("worst_unrealized_drawdown_bps", None), None)
    if max_unreal_bps is not None:
        if worst_unreal_bps is None:
            ok = False
            reasons.append("missing_worst_unrealized_drawdown_bps")
        elif float(worst_unreal_bps) > float(max_unreal_bps):
            ok = False
            reasons.append(f"worst_unrealized_drawdown_bps={float(worst_unreal_bps):.2f} cap={float(max_unreal_bps):.2f}")

    cost = roi.get("cost", {}) if isinstance(roi.get("cost", {}), dict) else {}
    total_cost_bps_p90 = _safe_float(cost.get("total_cost_bps_p90", None), None)
    if max_total_cost_p90 is not None:
        if total_cost_bps_p90 is None:
            ok = False
            reasons.append("missing_total_cost_bps_p90")
        elif float(total_cost_bps_p90) > float(max_total_cost_p90):
            ok = False
            reasons.append(f"total_cost_bps_p90={float(total_cost_bps_p90):.2f} cap={float(max_total_cost_p90):.2f}")

    funding_loss_bps = _safe_float(cost.get("funding_loss_bps_of_cap", None), None)
    if max_funding_loss_bps is not None:
        if funding_loss_bps is None:
            ok = False
            reasons.append("missing_funding_loss_bps_of_cap")
        elif float(funding_loss_bps) > float(max_funding_loss_bps):
            ok = False
            reasons.append(f"funding_loss_bps_of_cap={float(funding_loss_bps):.2f} cap={float(max_funding_loss_bps):.2f}")

    return {
        "ts_ms": _now_ms(),
        "ok": bool(ok),
        "output_dir": out_dir.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "cfg": cfg,
        "roi_baseline": roi,
        "reasons": reasons,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/roi_baseline_gate_policy_live.json")
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(output_dir, str(args.cfg))
    if bool(args.write_report):
        out = Path(output_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)
        (out / "roi_baseline_gate_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())
