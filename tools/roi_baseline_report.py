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


def _read_jsonl_tail(path: Path, limit: int) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return []
    out: list[dict] = []
    for ln in lines[-limit:]:
        s = (ln or "").strip()
        if not s:
            continue
        if s.startswith("\ufeff"):
            s = s.lstrip("\ufeff")
        try:
            obj = json.loads(s)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _safe_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default


def _safe_int(x, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return default


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _resolve_cfg_path(p: str) -> Path:
    s = str(p or "").strip()
    if not s:
        return Path("")
    pp = Path(s)
    if pp.is_absolute():
        return pp
    return _repo_root() / pp


def _extract_max_total_notional(out_dir: Path) -> float | None:
    health = _read_json(out_dir / "healthcheck.json")
    policy_path = str(health.get("policy_path", "") or "").strip()
    if not policy_path:
        return None
    pol = _read_json(_resolve_cfg_path(policy_path))
    limits = pol.get("limits", {}) if isinstance(pol.get("limits", {}), dict) else {}
    v = _safe_float(limits.get("max_total_notional", 0), 0.0)
    return v if v > 0 else None


def _gate_summary(out_dir: Path, lookback: int) -> dict:
    runs_root = out_dir / "acceptance_runs"
    if not runs_root.exists():
        return {"runs": 0, "ok_rate": None, "consecutive_go": 0, "last": None}
    dirs = sorted([p for p in runs_root.iterdir() if p.is_dir()], key=lambda p: p.name, reverse=True)[:lookback]
    rows = []
    ok = 0
    streak = 0
    last = None
    for d in dirs:
        rep = _read_json(d / "production_gate_report.json")
        if not rep:
            continue
        row = {"run_id": d.name, "ok": bool(rep.get("ok")), "profile": rep.get("profile"), "failed": rep.get("failed")}
        rows.append(row)
        if last is None:
            last = row
        if bool(rep.get("ok")):
            ok += 1
            if streak == len(rows) - 1:
                streak += 1
        else:
            if streak == len(rows) - 1:
                break
    rate = float(ok / len(rows)) if rows else None
    return {"runs": len(rows), "ok_rate": rate, "consecutive_go": streak, "last": last, "recent": rows[:8]}


def _risk_events_summary(out_dir: Path, window_hours: float) -> dict:
    cutoff = _now_ms() - int(max(0.1, float(window_hours)) * 3600 * 1000)
    evs = _read_jsonl_tail(out_dir / "risk_events.jsonl", limit=5000)
    halt = 0
    only_reduce = 0
    last = None
    for e in evs:
        ts = _safe_int(e.get("ts_ms", 0), 0)
        if ts <= 0:
            continue
        if last is None or ts > _safe_int(last.get("ts_ms", 0), 0):
            last = e
        if ts < cutoff:
            continue
        mode = str(e.get("new_mode", "") or "").upper()
        if mode == "HALT":
            halt += 1
        if mode == "ONLY_REDUCE":
            only_reduce += 1
    return {"window_hours": float(window_hours), "halt_count": int(halt), "only_reduce_count": int(only_reduce), "last": last}


def _pnl_exposure_summary(out_dir: Path, window_hours: float) -> dict:
    cutoff = _now_ms() - int(max(0.1, float(window_hours)) * 3600 * 1000)
    rows = _read_jsonl_tail(out_dir / "live_pnl_snapshot.jsonl", limit=8000)
    max_notional = None
    worst_unreal_bps = None
    worst_unreal = None
    last = None
    for r in rows:
        ts = _safe_int(r.get("ts_ms", 0), 0)
        if ts <= 0:
            continue
        if last is None or ts > _safe_int(last.get("ts_ms", 0), 0):
            last = r
        if ts < cutoff:
            continue
        acct = r.get("account", {}) if isinstance(r.get("account", {}), dict) else {}
        n = _safe_float(acct.get("total_notional", 0.0), 0.0)
        u = _safe_float(acct.get("total_unrealized_pnl", 0.0), 0.0)
        if n <= 0:
            continue
        if max_notional is None or n > float(max_notional):
            max_notional = float(n)
        bps = max(0.0, -float(u) / float(n) * 10000.0)
        if worst_unreal_bps is None or bps > float(worst_unreal_bps):
            worst_unreal_bps = float(bps)
            worst_unreal = float(u)
    return {
        "window_hours": float(window_hours),
        "max_total_notional": max_notional,
        "worst_unrealized_pnl": worst_unreal,
        "worst_unrealized_drawdown_bps": worst_unreal_bps,
        "last": last,
    }


def _cost_summary(out_dir: Path) -> dict:
    daily = _read_json(out_dir / "daily_status.json")
    attr = daily.get("attribution", {}) if isinstance(daily.get("attribution", {}), dict) else {}
    cap = _extract_max_total_notional(out_dir)
    funding = _safe_float(attr.get("funding", 0.0), 0.0)
    funding_loss = max(0.0, -float(funding))
    funding_loss_bps_of_cap = None
    if cap and cap > 0:
        funding_loss_bps_of_cap = float(funding_loss / float(cap) * 10000.0)

    cost = _read_json(out_dir / "cost_deviation_report.json")
    obs = cost.get("observed", {}) if isinstance(cost.get("observed", {}), dict) else {}
    fee_bps = obs.get("fee_bps", None)
    slip_p90 = obs.get("adverse_slippage_bps_p90", None)
    total_cost_bps_p90 = None
    try:
        if fee_bps is not None and slip_p90 is not None:
            total_cost_bps_p90 = float(fee_bps) + max(0.0, float(slip_p90))
    except Exception:
        total_cost_bps_p90 = None

    return {
        "attribution": {
            "net_income": attr.get("net_income"),
            "realized_pnl": attr.get("realized_pnl"),
            "fees": attr.get("fees"),
            "funding": funding,
        },
        "cap_max_total_notional": cap,
        "funding_loss": funding_loss,
        "funding_loss_bps_of_cap": funding_loss_bps_of_cap,
        "observed_fee_bps": fee_bps,
        "observed_adverse_slippage_bps_p90": slip_p90,
        "total_cost_bps_p90": total_cost_bps_p90,
    }


def build_report(output_dir: str, *, gate_lookback: int = 20, window_hours: float = 24.0) -> dict:
    out_dir = Path(str(output_dir or "reports")).resolve()
    return {
        "ts_ms": _now_ms(),
        "ok": True,
        "output_dir": out_dir.as_posix(),
        "gate": _gate_summary(out_dir, lookback=int(gate_lookback)),
        "risk_events": _risk_events_summary(out_dir, window_hours=float(window_hours)),
        "pnl_exposure": _pnl_exposure_summary(out_dir, window_hours=float(window_hours)),
        "cost": _cost_summary(out_dir),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--gate-lookback", type=int, default=20)
    ap.add_argument("--window-hours", type=float, default=24.0)
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(output_dir, gate_lookback=int(args.gate_lookback), window_hours=float(args.window_hours))
    if bool(args.write):
        out = Path(output_dir).resolve()
        out.mkdir(parents=True, exist_ok=True)
        (out / "roi_baseline_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

