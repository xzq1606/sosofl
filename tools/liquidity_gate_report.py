from __future__ import annotations

import argparse
import json
import os
import time
from collections import deque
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


def _render_md(rep: dict) -> str:
    lines = [
        "# Liquidity Gate Summary",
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
    m5 = _read_json(out_root / str(inputs_cfg.get("m5_exec_quality_report", "m5_exec_quality_report.json") or "m5_exec_quality_report.json"))
    cd = _read_json(out_root / str(inputs_cfg.get("cost_deviation_report", "cost_deviation_report.json") or "cost_deviation_report.json"))
    cd_events = _read_jsonl_tail(out_root / str(inputs_cfg.get("cost_deviation_events", "cost_deviation_events.jsonl") or "cost_deviation_events.jsonl"), limit=_to_int(inputs_cfg.get("cd_events_lookback", 28), 28))

    slip_bps_m5_p90 = None
    try:
        slip = m5.get("adverse_slippage_bps", {}) if isinstance(m5.get("adverse_slippage_bps", {}), dict) else {}
        slip_bps_m5_p90 = _to_float(slip.get("p90", None), None)
    except Exception:
        slip_bps_m5_p90 = None

    obs_fee = None
    obs_slip = None
    try:
        obs = cd.get("observed", {}) if isinstance(cd.get("observed", {}), dict) else {}
        obs_fee = _to_float(obs.get("fee_bps", None), None)
        obs_slip = _to_float(obs.get("adverse_slippage_bps_p90", None), None)
    except Exception:
        obs_fee = None
        obs_slip = None

    slip_series = []
    for e in cd_events:
        obs = e.get("observed", {}) if isinstance(e.get("observed", {}), dict) else {}
        sb = obs.get("adverse_slippage_bps_p90", None)
        if sb is not None:
            v = _to_float(sb, None)
            if v is not None:
                slip_series.append(float(v))
    slip_p90_series = _quantile(slip_series, 0.90)

    reasons: list[str] = []
    warnings: list[str] = []

    cap_slip_p90 = _to_float(constraints.get("slippage_p90_bps_cap", 20.0), 20.0) or 20.0
    cap_fee = _to_float(constraints.get("fee_bps_cap", 8.0), 8.0) or 8.0

    if slip_bps_m5_p90 is not None and float(slip_bps_m5_p90) > float(cap_slip_p90):
        reasons.append(f"m5_slippage_p90_bps={float(slip_bps_m5_p90):.4f} cap={float(cap_slip_p90):.4f}")
    if obs_slip is not None and float(obs_slip) > float(cap_slip_p90):
        warnings.append(f"cost_deviation_slippage_p90_bps={float(obs_slip):.4f} cap={float(cap_slip_p90):.4f}")
    if slip_p90_series is not None and float(slip_p90_series) > float(cap_slip_p90):
        warnings.append(f"cost_deviation_events_slippage_p90_bps={float(slip_p90_series):.4f} cap={float(cap_slip_p90):.4f}")
    if obs_fee is not None and float(obs_fee) > float(cap_fee):
        warnings.append(f"cost_deviation_fee_bps={float(obs_fee):.4f} cap={float(cap_fee):.4f}")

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
        fail_action = str(actions_cfg.get("fail_action", "REDUCE_POSITION_SIZE") or "REDUCE_POSITION_SIZE").strip().upper()
        if status == "FAIL":
            suggested_actions.append({"action": fail_action, "reason": "liquidity_gate_fail"})
        if status == "WARN":
            suggested_actions.append({"action": warn_action, "reason": "liquidity_gate_warn"})

    return {
        "schema": "liquidity_gate_report_v1",
        "ts_ms": int(now_ms),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "mode": mode,
        "status": status,
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "inputs": {
            "m5_exec_quality_report": (out_root / str(inputs_cfg.get("m5_exec_quality_report", "m5_exec_quality_report.json") or "m5_exec_quality_report.json")).as_posix(),
            "cost_deviation_report": (out_root / str(inputs_cfg.get("cost_deviation_report", "cost_deviation_report.json") or "cost_deviation_report.json")).as_posix(),
            "cost_deviation_events": (out_root / str(inputs_cfg.get("cost_deviation_events", "cost_deviation_events.jsonl") or "cost_deviation_events.jsonl")).as_posix(),
        },
        "metrics": {
            "m5_slippage_p90_bps": slip_bps_m5_p90,
            "cost_deviation_slippage_p90_bps": obs_slip,
            "cost_deviation_fee_bps": obs_fee,
            "cost_deviation_events_slippage_p90_bps_p90": slip_p90_series,
        },
        "thresholds": {"slippage_p90_bps_cap": float(cap_slip_p90), "fee_bps_cap": float(cap_fee)},
        "ok": status in {"PASS", "WARN"},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/liquidity_gate_policy.json")
    ap.add_argument("--write-report", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    out_root = Path(out_dir).resolve()
    if bool(args.write_report):
        _write_json(out_root / "liquidity_gate_report.json", rep)
    if bool(args.write_md):
        (out_root / "liquidity_gate_summary.md").write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps({"ok": bool(rep.get("ok", False)), "status": rep.get("status"), "reasons": (rep.get("reasons") or [])[:8]}, ensure_ascii=False))
    if str(rep.get("mode", "")).strip().lower() == "enforce" and str(rep.get("status", "")).strip().upper() == "FAIL":
        raise SystemExit("liquidity_gate FAIL (enforce)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

