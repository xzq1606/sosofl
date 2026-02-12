from __future__ import annotations

import argparse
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


def _safe_float(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


def build_report(output_dir: str, cfg_path: str) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve()) if str(cfg_path or "").strip() else {}

    current_notional = _safe_float(os.environ.get("MAX_TOTAL_NOTIONAL", None), None)
    try:
        if cfg.get("current_max_total_notional", None) is not None:
            current_notional = _safe_float(cfg.get("current_max_total_notional"), current_notional)
    except Exception:
        current_notional = current_notional

    squeeze_tier = str((_read_json(out_root / "pump_fade_gate_report.json") or {}).get("tier", "") or "").upper()
    tail_tier = str((_read_json(out_root / "tail_risk_gate_report.json") or {}).get("tier", "") or "").upper()

    m14 = _read_json(out_root / "m14_profitability_report.json")
    sum_net = _safe_float(m14.get("sum_net_income", None), None)
    dd_abs = _safe_float(m14.get("max_drawdown_abs", None), None)

    profit_cfg = cfg.get("profitability", {}) if isinstance(cfg.get("profitability", {}), dict) else {}
    min_net_after_slippage = _safe_float(profit_cfg.get("min_net_after_slippage_usdt", 0.0), 0.0)
    max_dd_abs = _safe_float(profit_cfg.get("max_drawdown_abs_usdt", None), None)

    cd = _read_json(out_root / "cost_deviation_report.json")
    obs = cd.get("observed", {}) if isinstance(cd.get("observed", {}), dict) else {}
    inp = cd.get("inputs", {}) if isinstance(cd.get("inputs", {}), dict) else {}
    slip_bps = _safe_float(obs.get("adverse_slippage_bps_mean", None), None)
    notional_traded = _safe_float(inp.get("trade_notional_usdt", None), None)
    slip_cost = None
    if slip_bps is not None and notional_traded is not None and float(notional_traded) > 0:
        slip_cost = float(notional_traded) * max(0.0, float(slip_bps)) / 10000.0
    net_after_slip = None
    if sum_net is not None and slip_cost is not None:
        net_after_slip = float(sum_net) - float(slip_cost)

    reasons: list[str] = []
    scaler = 1.0
    if squeeze_tier in {"NO_GO"}:
        scaler = 0.0
        reasons.append("squeeze=NO_GO")
    elif squeeze_tier in {"CAUTION"}:
        scaler = min(float(scaler), 0.5)
        reasons.append("squeeze=CAUTION")

    if tail_tier in {"NO_GO"}:
        scaler = min(float(scaler), 0.0)
        reasons.append("tail_risk=NO_GO")
    elif tail_tier in {"CAUTION"}:
        scaler = min(float(scaler), 0.5)
        reasons.append("tail_risk=CAUTION")

    if net_after_slip is not None and float(net_after_slip) < float(min_net_after_slippage or 0.0):
        scaler = min(float(scaler), 0.5)
        reasons.append(f"net_after_slippage<{float(min_net_after_slippage):.6f}")

    if max_dd_abs is not None and dd_abs is not None and float(dd_abs) > float(max_dd_abs):
        scaler = min(float(scaler), 0.5)
        reasons.append(f"drawdown_abs>{float(max_dd_abs):.6f}")

    execq = _read_json(out_root / "exec_quality_redline_report.json")
    if isinstance(execq, dict) and execq and not bool(execq.get("ok", True)):
        scaler = min(float(scaler), 0.5)
        reasons.append("exec_quality_redline=FAIL")

    costr = _read_json(out_root / "cost_deviation_redline_report.json")
    if isinstance(costr, dict) and costr and not bool(costr.get("ok", True)):
        scaler = min(float(scaler), 0.5)
        reasons.append("cost_deviation_redline=FAIL")

    recommended_notional = None
    if current_notional is not None:
        recommended_notional = max(0.0, float(current_notional) * float(scaler))

    ok = True
    status = "OK"
    if float(scaler) < 1.0:
        status = "REDUCE"
    if float(scaler) <= 0.0:
        status = "HALT"

    suggested_actions: list[dict] = []
    if float(scaler) < 1.0:
        suggested_actions.append(
            {
                "action": "REDUCE_NOTIONAL",
                "reason": "notional_scaler:" + status,
                "detail": [
                    f"scaler={float(scaler):.4f}",
                    (f"recommended_max_total_notional={float(recommended_notional):.6f}" if recommended_notional is not None else "recommended_max_total_notional=null"),
                    *reasons[:8],
                ],
                "ref": (out_root / "notional_scaler_report.json").as_posix(),
            }
        )

    return {
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "ok": bool(ok),
        "status": status,
        "scaler": float(scaler),
        "current_max_total_notional": current_notional,
        "recommended_max_total_notional": recommended_notional,
        "inputs": {
            "squeeze_tier": squeeze_tier or None,
            "tail_risk_tier": tail_tier or None,
            "m14_sum_net_income": sum_net,
            "m14_max_drawdown_abs": dd_abs,
            "trade_notional_usdt": notional_traded,
            "adverse_slippage_bps_mean": slip_bps,
            "slippage_cost_usdt": slip_cost,
            "net_after_slippage_usdt": net_after_slip,
        },
        "reasons": reasons,
        "suggested_actions": suggested_actions,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default=os.environ.get("OUTPUT_DIR", "reports"))
    ap.add_argument("--cfg", default="configs/notional_scaler_policy.json")
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args(argv)

    out_dir = str(args.output_dir or "").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    if bool(args.write_report):
        p = Path(out_dir).resolve() / "notional_scaler_report.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
