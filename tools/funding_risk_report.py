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
        "# Funding Risk Summary",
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
    snap_name = str(inputs_cfg.get("snapshot_prefer", "live_pnl_snapshot.jsonl") or "live_pnl_snapshot.jsonl")
    snap_path = out_root / snap_name
    lookback = _to_int(inputs_cfg.get("lookback_snapshots", 240), 240)
    rows = _read_jsonl_tail(snap_path, limit=max(1, int(lookback)))
    rows.sort(key=lambda x: _to_int(x.get("ts_ms", 0), 0))

    series_bps: list[float] = []
    series_raw: list[dict] = []
    for r in rows:
        ts = _to_int(r.get("ts_ms", 0), 0)
        acc = r.get("account", {}) if isinstance(r.get("account", {}), dict) else {}
        inc = r.get("income_24h", {}) if isinstance(r.get("income_24h", {}), dict) else {}
        total_notional = _to_float(acc.get("total_notional", None), None)
        funding = _to_float(inc.get("funding", None), None)
        if total_notional is None or total_notional <= 0:
            continue
        if funding is None:
            continue
        bps = float(funding) / float(total_notional) * 10000.0
        series_bps.append(float(bps))
        series_raw.append({"ts_ms": int(ts) if ts > 0 else None, "funding_24h": float(funding), "total_notional": float(total_notional), "funding_bps_24h": float(bps)})

    reasons: list[str] = []
    warnings: list[str] = []

    if not series_bps:
        warnings.append("missing_funding_series_in_snapshots")
        status = "WARN"
    else:
        neg = sum(1 for x in series_bps if float(x) < 0.0)
        flip = 0
        prev = None
        for x in series_bps:
            s = 1 if float(x) >= 0 else -1
            if prev is not None and s != prev:
                flip += 1
            prev = s
        p10 = _quantile(series_bps, 0.10)
        p50 = _quantile(series_bps, 0.50)
        p90 = _quantile(series_bps, 0.90)
        neg_frac = float(neg) / float(len(series_bps))

        max_neg_frac = float(_to_float(constraints.get("max_negative_frac", 0.25), 0.25) or 0.25)
        max_flip = _to_int(constraints.get("max_sign_flips", 6), 6)
        p10_floor = _to_float(constraints.get("p10_bps_floor", -8.0), -8.0)

        status = "PASS"
        if p10 is not None and p10 < float(p10_floor):
            reasons.append(f"funding_bps_24h_p10={float(p10):.4f} floor={float(p10_floor):.4f}")
        if float(neg_frac) > float(max_neg_frac):
            reasons.append(f"funding_negative_frac={float(neg_frac):.4f} cap={float(max_neg_frac):.4f}")
        if int(flip) > int(max_flip):
            warnings.append(f"funding_sign_flips={int(flip)} cap={int(max_flip)}")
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
            suggested_actions.append({"action": fail_action, "reason": "funding_risk_fail"})
        if status == "WARN":
            suggested_actions.append({"action": warn_action, "reason": "funding_risk_warn"})

    return {
        "schema": "funding_risk_report_v1",
        "ts_ms": int(now_ms),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "mode": mode,
        "status": status,
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "inputs": {"snapshot_path": snap_path.as_posix(), "lookback_snapshots": int(lookback)},
        "metrics": {
            "n_points": int(len(series_bps)),
            "funding_bps_24h_p10": _quantile(series_bps, 0.10),
            "funding_bps_24h_p50": _quantile(series_bps, 0.50),
            "funding_bps_24h_p90": _quantile(series_bps, 0.90),
        },
        "series_tail": series_raw[-20:],
        "ok": status in {"PASS", "WARN"},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/funding_risk_policy.json")
    ap.add_argument("--write-report", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    out_root = Path(out_dir).resolve()
    if bool(args.write_report):
        _write_json(out_root / "funding_risk_report.json", rep)
    if bool(args.write_md):
        (out_root / "funding_risk_summary.md").write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps({"ok": bool(rep.get("ok", False)), "status": rep.get("status"), "reasons": (rep.get("reasons") or [])[:8]}, ensure_ascii=False))
    if str(rep.get("mode", "")).strip().lower() == "enforce" and str(rep.get("status", "")).strip().upper() == "FAIL":
        raise SystemExit("funding_risk FAIL (enforce)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

