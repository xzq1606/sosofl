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
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _load_cfg(cfg_path: str) -> dict:
    p = Path(str(cfg_path)).resolve()
    return _read_json(p) if p.exists() else {}


def _to_float(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


def _risk_policy_max_total_notional() -> float | None:
    rp = str(os.environ.get("RISK_POLICY_PATH", "") or "").strip()
    if not rp:
        return None
    p = Path(rp)
    if not p.is_absolute():
        try:
            p = Path(__file__).resolve().parents[1] / rp
        except Exception:
            p = Path(rp)
    if not p.exists():
        return None
    obj = _read_json(p)
    lim = obj.get("limits", {}) if isinstance(obj.get("limits", {}), dict) else {}
    v = _to_float(lim.get("max_total_notional", None), None)
    if v is None or float(v) <= 0:
        return None
    return float(v)


def _read_live_pnl_daily(path: Path, *, window_days: int) -> list[dict]:
    if not path.exists():
        return []
    try:
        rows = list(csv.DictReader(path.read_text(encoding="utf-8", errors="ignore").splitlines()))
    except Exception:
        return []
    out: list[dict] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        date = str(r.get("date", "") or "").strip()
        if not date:
            continue
        net = _to_float(r.get("net_income", None), 0.0) or 0.0
        out.append({"date": date, "net_income": float(net)})
    if not out:
        return []
    if window_days > 0:
        out = out[-int(window_days) :]
    return out


def _compute_max_drawdown(pnls: list[float]) -> float:
    peak = 0.0
    eq = 0.0
    max_dd = 0.0
    for x in pnls:
        eq += float(x)
        peak = max(peak, eq)
        max_dd = max(max_dd, peak - eq)
    return float(max_dd)


def _max_consecutive_losses(pnls: list[float]) -> int:
    cur = 0
    best = 0
    for x in pnls:
        if float(x) < 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return int(best)


def build_report(output_dir: str, cfg_path: str = "configs/tail_risk_gate_policy.json") -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _load_cfg(cfg_path)

    live_pnl_daily_csv = str(cfg.get("live_pnl_daily_csv", "live_pnl_daily.csv") or "live_pnl_daily.csv")
    window_days = int(cfg.get("window_days", 7) or 7)
    min_days = int(cfg.get("min_days", 3) or 3)
    require_pnl_csv = bool(cfg.get("require_pnl_csv", False))
    decision_weight_mult = cfg.get("decision_weight_mult", {}) if isinstance(cfg.get("decision_weight_mult", {}), dict) else {}
    go_weight_mult = float(decision_weight_mult.get("go", 1.0) or 1.0)
    caution_weight_mult = float(decision_weight_mult.get("caution", 0.5) or 0.5)
    no_go_weight_mult = float(decision_weight_mult.get("no_go", 0.0) or 0.0)

    high = cfg.get("high_risk", {}) if isinstance(cfg.get("high_risk", {}), dict) else {}
    caution = cfg.get("caution", {}) if isinstance(cfg.get("caution", {}), dict) else {}

    max_total_notional = _to_float(os.environ.get("MAX_TOTAL_NOTIONAL", None), None)
    if max_total_notional is None:
        max_total_notional = _to_float(cfg.get("max_total_notional", None), None)
    if max_total_notional is None:
        max_total_notional = _risk_policy_max_total_notional()

    p = out_root / live_pnl_daily_csv
    tail = _read_live_pnl_daily(p, window_days=window_days)
    pnls = [float(x.get("net_income", 0.0) or 0.0) for x in tail]

    reasons: list[str] = []
    caution_reasons: list[str] = []

    if require_pnl_csv and not p.exists():
        reasons.append("missing_live_pnl_daily_csv")
    if p.exists() and len(tail) == 0:
        reasons.append("empty_live_pnl_daily_csv")

    days_covered = int(len(tail))
    sum_net = float(sum(pnls)) if pnls else 0.0
    max_dd_abs = _compute_max_drawdown(pnls) if pnls else 0.0
    worst_day = min(pnls) if pnls else 0.0
    max_consec_loss_days = _max_consecutive_losses(pnls) if pnls else 0

    max_dd_pct = None
    if max_total_notional is not None and float(max_total_notional) > 0:
        max_dd_pct = float(max_dd_abs / float(max_total_notional) * 100.0)

    if days_covered > 0 and days_covered < int(min_days):
        caution_reasons.append(f"low_sample days_covered={days_covered} need>={int(min_days)}")

    hr_max_dd_abs = _to_float(high.get("max_drawdown_abs_gt", None), None)
    hr_max_dd_pct = _to_float(high.get("max_drawdown_pct_of_max_notional_gt", None), None)
    hr_worst_day_lt = _to_float(high.get("worst_day_net_income_lt", None), None)
    hr_consec_loss_gt = _to_float(high.get("max_consecutive_loss_days_gt", None), None)

    if days_covered > 0:
        if hr_max_dd_abs is not None and float(max_dd_abs) > float(hr_max_dd_abs):
            reasons.append(f"max_drawdown_abs_gt dd={max_dd_abs:.4f} cap={float(hr_max_dd_abs):.4f}")
        if hr_max_dd_pct is not None and max_dd_pct is not None and float(max_dd_pct) > float(hr_max_dd_pct):
            reasons.append(f"max_drawdown_pct_gt dd_pct={max_dd_pct:.4f} cap={float(hr_max_dd_pct):.4f}")
        if hr_worst_day_lt is not None and float(worst_day) < float(hr_worst_day_lt):
            reasons.append(f"worst_day_net_income_lt worst={worst_day:.4f} cap={float(hr_worst_day_lt):.4f}")
        if hr_consec_loss_gt is not None and int(max_consec_loss_days) > int(float(hr_consec_loss_gt)):
            reasons.append(f"max_consecutive_loss_days_gt n={int(max_consec_loss_days)} cap={int(float(hr_consec_loss_gt))}")

    ct_max_dd_abs = _to_float(caution.get("max_drawdown_abs_gt", None), None)
    ct_max_dd_pct = _to_float(caution.get("max_drawdown_pct_of_max_notional_gt", None), None)
    ct_worst_day_lt = _to_float(caution.get("worst_day_net_income_lt", None), None)
    ct_consec_loss_gt = _to_float(caution.get("max_consecutive_loss_days_gt", None), None)
    if days_covered > 0:
        if ct_max_dd_abs is not None and float(max_dd_abs) > float(ct_max_dd_abs):
            caution_reasons.append(f"caution_max_drawdown_abs_gt dd={max_dd_abs:.4f} cap={float(ct_max_dd_abs):.4f}")
        if ct_max_dd_pct is not None and max_dd_pct is not None and float(max_dd_pct) > float(ct_max_dd_pct):
            caution_reasons.append(f"caution_max_drawdown_pct_gt dd_pct={max_dd_pct:.4f} cap={float(ct_max_dd_pct):.4f}")
        if ct_worst_day_lt is not None and float(worst_day) < float(ct_worst_day_lt):
            caution_reasons.append(f"caution_worst_day_net_income_lt worst={worst_day:.4f} cap={float(ct_worst_day_lt):.4f}")
        if ct_consec_loss_gt is not None and int(max_consec_loss_days) > int(float(ct_consec_loss_gt)):
            caution_reasons.append(f"caution_max_consecutive_loss_days_gt n={int(max_consec_loss_days)} cap={int(float(ct_consec_loss_gt))}")

    hard_ok = len(reasons) == 0
    tier = "NO_GO"
    weight_mult = float(no_go_weight_mult)
    if hard_ok:
        tier = "GO"
        weight_mult = float(go_weight_mult)
        if caution_reasons:
            tier = "CAUTION"
            weight_mult = float(caution_weight_mult)
    ok = tier != "NO_GO"
    all_reasons = list(reasons) + list(caution_reasons)

    return {
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "ok": bool(ok),
        "tier": str(tier),
        "reasons": all_reasons,
        "hard_reasons": reasons,
        "caution_reasons": caution_reasons,
        "decision_weight_mult": float(weight_mult),
        "inputs": {
            "live_pnl_daily_csv": p.as_posix(),
            "window_days": int(window_days),
            "min_days": int(min_days),
            "require_pnl_csv": bool(require_pnl_csv),
            "max_total_notional": max_total_notional,
            "high_risk": high,
            "caution": caution,
            "decision_weight_mult": {"go": float(go_weight_mult), "caution": float(caution_weight_mult), "no_go": float(no_go_weight_mult)},
        },
        "stats": {
            "days_covered": int(days_covered),
            "sum_net_income": float(sum_net),
            "max_drawdown_abs": float(max_dd_abs),
            "max_drawdown_pct_of_max_notional": float(max_dd_pct) if max_dd_pct is not None else None,
            "worst_day_net_income": float(worst_day),
            "max_consecutive_loss_days": int(max_consec_loss_days),
            "latest_date": (str(tail[-1].get("date", "") or "").strip() if tail else None),
        },
        "tail": tail[-14:] if tail else [],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/tail_risk_gate_policy.json")
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args()

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out, str(args.cfg))
    if bool(args.write_report):
        p = Path(out) / "tail_risk_gate_report.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"WROTE {p.as_posix()}")
    else:
        print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())
