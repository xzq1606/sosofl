from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _tail_csv(path: Path) -> list[dict]:
    try:
        rows = list(csv.DictReader(path.read_text(encoding="utf-8", errors="ignore").splitlines()))
        return [r for r in rows if isinstance(r, dict)]
    except Exception:
        return []


def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return float(default)


def _to_int(x, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return int(default)


def _mean(xs: list[float]) -> float:
    return (sum(xs) / len(xs)) if xs else 0.0


def _last_n_beta_scans(scan_dir: Path, n: int) -> list[Path]:
    if not scan_dir.exists():
        return []
    paths = sorted(scan_dir.glob("beta_scan_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    return paths[: max(0, int(n))]


def _compute_scan_stats(scan_csv: Path, symbols: set[str]) -> dict:
    rows = _tail_csv(scan_csv)
    keep = []
    for r in rows:
        sym = str(r.get("symbol", "") or "").strip()
        if sym in symbols:
            keep.append(r)
    betas = [float(r.get("beta_capture", 0.0) or 0.0) for r in keep]
    tcs = [_to_int(r.get("trade_count", 0), 0) for r in keep]
    dds = [abs(float(r.get("max_drawdown", 0.0) or 0.0)) for r in keep]
    return {
        "scan_csv": scan_csv.as_posix(),
        "symbols": sorted(symbols),
        "symbols_found": [str(r.get("symbol", "")) for r in keep],
        "mean_beta_capture": _mean(betas),
        "max_beta_capture": max(betas) if betas else 0.0,
        "min_beta_capture": min(betas) if betas else 0.0,
        "max_trade_count": max(tcs) if tcs else 0,
        "max_drawdown_abs": max(dds) if dds else 0.0,
    }


def _only_reduce_ratio(output_dir: Path, lookback_hours: float) -> dict:
    p = output_dir / "risk_events.jsonl"
    if not p.exists():
        return {"ok": True, "ratio": 0.0, "reason": "missing_risk_events"}
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - int(float(lookback_hours) * 3600 * 1000)

    events = []
    last_before = None
    with p.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = (line or "").strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            ts = _to_int(obj.get("ts_ms", 0), 0)
            if ts <= 0:
                continue
            if ts < start_ms:
                if last_before is None or ts > _to_int(last_before.get("ts_ms", 0), 0):
                    last_before = obj
                continue
            if ts <= end_ms:
                events.append(obj)

    events.sort(key=lambda x: _to_int(x.get("ts_ms", 0), 0))
    mode = str((last_before or {}).get("new_mode", "NORMAL") or "NORMAL").upper()
    t_cur = start_ms
    only_ms = 0
    total_ms = max(1, end_ms - start_ms)
    for ev in events:
        t = _to_int(ev.get("ts_ms", 0), 0)
        if t <= t_cur:
            mode = str(ev.get("new_mode", mode) or mode).upper()
            continue
        dt = min(end_ms, t) - t_cur
        if mode == "ONLY_REDUCE":
            only_ms += dt
        t_cur = t
        mode = str(ev.get("new_mode", mode) or mode).upper()
    if t_cur < end_ms and mode == "ONLY_REDUCE":
        only_ms += end_ms - t_cur
    ratio = float(only_ms) / float(total_ms)
    return {"ok": True, "ratio": ratio, "lookback_hours": float(lookback_hours), "start_ms": start_ms, "end_ms": end_ms}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", required=True)
    ap.add_argument("--cfg", required=True)
    args = ap.parse_args()

    output_dir = Path(str(args.output_dir)).resolve()
    cfg_path = Path(str(args.cfg)).resolve()
    cfg = _read_json(cfg_path)

    scan_dir_s = str(cfg.get("beta_scan_dir", "") or "").strip()
    scan_dir = Path(scan_dir_s).resolve() if scan_dir_s else (output_dir / "experiments" / "directional_beta_scan_90d_1h")
    symbols = {str(x).strip() for x in (cfg.get("symbols", []) or []) if str(x).strip()}
    if not symbols:
        symbols = {"BTC/USDT", "ETH/USDT"}

    n = _to_int(cfg.get("beta_scan_history_n", 3), 3)
    scans = _last_n_beta_scans(scan_dir, n=n)
    if not scans:
        raise SystemExit(f"M15 FAIL: missing beta_scan_*.csv under {scan_dir.as_posix()}")

    min_beta = _to_float(cfg.get("min_beta_capture", 0.8), 0.8)
    fail_beta = _to_float(cfg.get("fail_beta_capture", 0.7), 0.7)
    fail_need = _to_int(cfg.get("consecutive_failures", 3), 3)
    max_tc = _to_int(cfg.get("max_trade_count_cap", 999999), 999999)
    max_dd_abs = _to_float(cfg.get("max_drawdown_abs", 1.0), 1.0)
    only_reduce_cap = cfg.get("only_reduce_ratio_cap", None)
    lookback_h = _to_float(cfg.get("only_reduce_lookback_hours", 24.0), 24.0)

    stats = [_compute_scan_stats(p, symbols) for p in scans]
    latest = stats[0]

    consecutive_fail = 0
    for st in stats:
        if float(st.get("mean_beta_capture", 0.0) or 0.0) < float(fail_beta):
            consecutive_fail += 1
        else:
            break

    beta_ok = float(latest["mean_beta_capture"]) >= float(min_beta)
    tc_ok = int(latest["max_trade_count"]) <= int(max_tc)
    dd_ok = float(latest["max_drawdown_abs"]) <= float(max_dd_abs)
    fail_ok = int(consecutive_fail) < int(fail_need)

    only_reduce = _only_reduce_ratio(output_dir, lookback_hours=float(lookback_h))
    only_reduce_ok = True
    if only_reduce_cap is not None:
        only_reduce_ok = float(only_reduce.get("ratio", 0.0) or 0.0) <= float(only_reduce_cap)

    ok = bool(beta_ok and tc_ok and dd_ok and fail_ok and only_reduce_ok)

    report = {
        "ok": ok,
        "cfg_path": cfg_path.as_posix(),
        "output_dir": output_dir.as_posix(),
        "scan_dir": scan_dir.as_posix(),
        "thresholds": {
            "min_beta_capture": min_beta,
            "fail_beta_capture": fail_beta,
            "consecutive_failures": fail_need,
            "max_trade_count_cap": max_tc,
            "max_drawdown_abs": max_dd_abs,
            "only_reduce_ratio_cap": only_reduce_cap,
            "only_reduce_lookback_hours": lookback_h,
        },
        "latest": latest,
        "consecutive_beta_fails": consecutive_fail,
        "only_reduce": only_reduce,
        "history": stats,
    }
    out_path = output_dir / "m15_directional_beta_report.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "report": out_path.as_posix()}, ensure_ascii=False, indent=2))
    if not ok:
        raise SystemExit("M15 FAIL")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

