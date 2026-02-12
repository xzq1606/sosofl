from __future__ import annotations

import argparse
import csv
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _parse_date(s: str) -> datetime | None:
    s = str(s or "").strip()
    if not s:
        return None
    for fmt in ["%Y-%m-%d", "%Y%m%d"]:
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except Exception:
            continue
    return None


def _read_live_pnl_daily(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        rows = list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))
    except Exception:
        return []
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        d = str(r.get("date", "") or "").strip()
        if not d:
            continue
        try:
            net = float(r.get("net_income", 0.0) or 0.0)
        except Exception:
            net = 0.0
        out.append({"date": d, "net_income": float(net)})
    out.sort(key=lambda x: str(x.get("date", "")))
    return out


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _to_f(x) -> float:
    try:
        return float(x)
    except Exception:
        return 0.0


def _extract_attribution(daily_status: dict | None) -> dict | None:
    if not isinstance(daily_status, dict):
        return None
    attr = daily_status.get("attribution")
    if not isinstance(attr, dict):
        return None
    fees = _to_f(attr.get("fees", 0.0))
    funding = _to_f(attr.get("funding", 0.0))
    realized = _to_f(attr.get("realized_pnl", 0.0))
    net = _to_f(attr.get("net_income", 0.0))
    total = abs(fees) + abs(funding) + abs(realized) + abs(net)
    shares = {
        "fees_share": (abs(fees) / total) if total > 0 else 0.0,
        "funding_share": (abs(funding) / total) if total > 0 else 0.0,
        "realized_pnl_share": (abs(realized) / total) if total > 0 else 0.0,
        "net_income_share": (abs(net) / total) if total > 0 else 0.0,
    }
    return {
        "fees": fees,
        "funding": funding,
        "realized_pnl": realized,
        "net_income": net,
        "shares_abs": shares,
    }


def _tail_jsonl(path: Path, limit: int = 5000) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return []
    if len(lines) > limit:
        lines = lines[-limit:]
    out: list[dict] = []
    for ln in lines:
        ln = (ln or "").strip()
        if not ln:
            continue
        if ln.startswith("\ufeff"):
            ln = ln.lstrip("\ufeff")
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _halt_count_in_window(risk_events: list[dict], start_ms: int, end_ms: int) -> int:
    cnt = 0
    for ev in risk_events:
        try:
            ts = int(float(ev.get("ts_ms", 0) or 0))
        except Exception:
            continue
        if ts <= 0 or ts < start_ms or ts > end_ms:
            continue
        mode = str(ev.get("new_mode", "") or "").upper()
        if mode == "HALT":
            cnt += 1
    return int(cnt)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--min-sum-net-income", type=float, default=0.0)
    ap.add_argument("--require-no-halt", action="store_true")
    ap.add_argument("--alert-on-fail", action="store_true")
    ap.add_argument("--warn-if-daily-stale-sec", type=int, default=36 * 3600)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    out_root = Path(output_dir)
    days = max(1, int(args.days))
    min_sum = float(args.min_sum_net_income)

    daily_path = out_root / "live_pnl_daily.csv"
    rows = _read_live_pnl_daily(daily_path)
    tail = rows[-days:] if len(rows) >= 1 else []
    days_covered = len(tail)
    sum_net = float(sum(float(x.get("net_income", 0.0) or 0.0) for x in tail))
    last_date = str(tail[-1].get("date")) if tail else None
    daily_age_sec = None
    if daily_path.exists():
        try:
            daily_age_sec = int(max(0, time.time() - daily_path.stat().st_mtime))
        except Exception:
            daily_age_sec = None

    window_start_dt = _parse_date(str(tail[0].get("date", ""))) if tail else None
    window_end_dt = _parse_date(str(tail[-1].get("date", ""))) if tail else None
    window_start_ms = int(window_start_dt.timestamp() * 1000) if window_start_dt else 0
    window_end_ms = int((window_end_dt + timedelta(days=1)).timestamp() * 1000) if window_end_dt else _now_ms()

    risk_path = out_root / "risk_events.jsonl"
    risk_events = _tail_jsonl(risk_path)
    halt_cnt = _halt_count_in_window(risk_events, window_start_ms, window_end_ms) if window_start_ms > 0 else 0

    status = "SKIP"
    reasons: list[str] = []
    ok = None

    if days_covered < days:
        status = "SKIP"
        ok = None
        reasons.append(f"days_covered={days_covered} need>={days}")
    else:
        ok = True
        status = "PASS"
        if sum_net < min_sum:
            ok = False
            status = "FAIL"
            reasons.append(f"sum_net_income={sum_net} need>={min_sum}")
        if bool(args.require_no_halt) and halt_cnt > 0:
            ok = False
            status = "FAIL"
            reasons.append(f"halt_count={halt_cnt}")
        if daily_age_sec is not None and int(daily_age_sec) > int(args.warn_if_daily_stale_sec):
            reasons.append(f"live_pnl_daily_stale_sec={int(daily_age_sec)}")

    daily_status_path = out_root / "daily_status.json"
    daily_status = _read_json(daily_status_path)
    attribution = _extract_attribution(daily_status)

    report = {
        "ok": ok,
        "status": status,
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "inputs": {
            "days": days,
            "min_sum_net_income": min_sum,
            "require_no_halt": bool(args.require_no_halt),
        },
        "window": {
            "start_date": str(tail[0].get("date")) if tail else None,
            "end_date": last_date,
            "days_covered": days_covered,
        },
        "pnl": {
            "sum_net_income": sum_net,
            "daily_path": daily_path.as_posix(),
            "daily_age_sec": daily_age_sec,
        },
        "attribution": {
            "path": daily_status_path.as_posix(),
            "summary": attribution,
        },
        "risk": {
            "halt_count": halt_cnt,
            "risk_events_path": risk_path.as_posix(),
        },
        "reasons": reasons,
    }

    out_path = out_root / "phase_e_profitability_soft_gate_report.json"
    _write_json(out_path, report)

    if status == "FAIL" and bool(args.alert_on_fail):
        _append_jsonl(
            out_root / "alerts.jsonl",
            {
                "ts_ms": _now_ms(),
                "kind": "phase_e_profitability_soft_gate",
                "severity": "WARNING",
                "status": "FAIL",
                "note": "SOFT_FAIL",
                "report": out_path.as_posix(),
                "days": days,
                "days_covered": days_covered,
                "sum_net_income": sum_net,
                "attribution": attribution,
                "reasons": reasons[:8],
            },
        )

    print(json.dumps({"status": status, "ok": ok, "report": out_path.as_posix(), "reasons": reasons}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
