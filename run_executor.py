import hashlib
import json
import os
import subprocess
import sys
import time
import csv
import calendar
import re
from pathlib import Path


def _sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()

def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _guard_phasee_env_consistency(output_dir: str) -> None:
    od = str(output_dir or "").strip().replace("\\", "/").lower()
    testnet = _is_yes(os.environ.get("BINANCE_TESTNET"))
    secrets_file = str(os.environ.get("BINANCE_SECRETS_FILE", "") or "").strip().lower()

    if testnet:
        if secrets_file and "mainnet" in secrets_file:
            raise SystemExit("Refusing: BINANCE_TESTNET=1 but BINANCE_SECRETS_FILE looks like mainnet")
        if "mainnet" in od:
            raise SystemExit("Refusing: BINANCE_TESTNET=1 but OUTPUT_DIR looks like mainnet")
    else:
        if secrets_file and (secrets_file.endswith("/binance.json") or secrets_file.endswith("\\binance.json")):
            raise SystemExit("Refusing: BINANCE_TESTNET=0 but BINANCE_SECRETS_FILE looks like testnet")
        if od.endswith("/phase_e_current") or "/phase_e_current/" in od:
            raise SystemExit("Refusing: BINANCE_TESTNET=0 but OUTPUT_DIR looks like testnet current dir")


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")

def _api_probe_fallback_category(api_probe: dict) -> str:
    err = str(api_probe.get("error", "") or "").strip().upper()
    if "TIMEOUT" in err:
        return "PROBE_TIMEOUT"
    if err.startswith("API_PROBE_FAILED_RC_"):
        return "PROBE_RC"
    if "INVALID_JSON" in err:
        return "PROBE_INVALID_JSON"
    if err:
        return "PROBE_FAILED"
    rc = _to_int(api_probe.get("returncode", 0), 0)
    if rc != 0:
        return "PROBE_RC"
    return ""


def _try_parse_json_obj(s: str) -> dict | None:
    ss = str(s or "").strip()
    if not ss:
        return None
    try:
        obj = json.loads(ss)
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _parse_ops_pause_reason(raw: str) -> dict:
    r = str(raw or "").strip()
    out: dict = {"reason_code": "OPS_PAUSE", "reason_detail": {"raw": r[:4000]}}
    if not r:
        return out
    up = r.upper()
    if up.startswith("EXECUTE_PLAN_MISSING_STOP_CONFIRM_FAILED:"):
        out["reason_code"] = "EXECUTE_PLAN_MISSING_STOP_CONFIRM_FAILED"
        parts = r.split(":", 2)
        if len(parts) >= 2 and parts[1].strip():
            out["reason_detail"]["symbol"] = parts[1].strip()
        if len(parts) >= 3 and parts[2].strip():
            out["reason_detail"]["detail"] = parts[2].strip()[:2000]
        return out
    if up.startswith("EXECUTE_PLAN_MISSING_STOP:"):
        out["reason_code"] = "EXECUTE_PLAN_MISSING_STOP"
        parts = r.split(":", 2)
        if len(parts) >= 2 and parts[1].strip():
            out["reason_detail"]["symbol"] = parts[1].strip()
        if len(parts) >= 3 and parts[2].strip():
            detail = parts[2].strip()
            out["reason_detail"]["detail"] = detail[:2000]
            m = re.search(r"\((\d{3})\s*,\s*(-\d+)\s*,\s*'([^']+)'", detail)
            if m:
                out["reason_detail"]["binance_http_status"] = _to_int(m.group(1), 0)
                out["reason_detail"]["binance_code"] = _to_int(m.group(2), 0)
                out["reason_detail"]["binance_msg"] = str(m.group(3) or "")[:500]
        return out
    if up.startswith("TIME_SKEW"):
        out["reason_code"] = "TIME_SKEW"
        return out
    if up.startswith("CONNECTIVITY_FAILED"):
        out["reason_code"] = "CONNECTIVITY_FAILED"
        return out
    if up.startswith("API_FETCH_FAILED") or up.startswith("API_FAILED"):
        out["reason_code"] = "API_FETCH_FAILED"
        return out
    return out


def _normalize_api_probe_from_subprocess(stdout: str, returncode: int, timeout_sec: float) -> dict:
    obj = _try_parse_json_obj(stdout)
    if obj and str(obj.get("kind", "") or "") == "BINANCE_PRIVATE_PROBE":
        obj["returncode"] = int(returncode)
        obj["timeout_sec"] = float(timeout_sec)
        if "error" not in obj:
            obj["error"] = f"api_probe_failed_rc_{int(returncode)}" if int(returncode) != 0 else ""
        if "stdout" not in obj:
            obj["stdout"] = (str(stdout or "").strip() or "")[:4000]
        return obj
    return {
        "ok": False,
        "kind": "BINANCE_PRIVATE_PROBE_WRAPPER",
        "error": f"api_probe_failed_rc_{int(returncode)}",
        "returncode": int(returncode),
        "timeout_sec": float(timeout_sec),
        "stdout": (str(stdout or "").strip() or "")[:4000],
        "results": [],
    }

def _repo_root() -> Path:
    raw = str(os.environ.get("QUANT_REPO_ROOT", "") or os.environ.get("REPO_ROOT", "") or "").strip()
    if raw:
        try:
            return Path(raw).resolve()
        except Exception:
            pass
    return Path(__file__).resolve().parent

def _tool_path(rel: str) -> str:
    return str((_repo_root() / rel).resolve())

def _get_unrealized_loss_warn_abs(limits: dict) -> float:
    raw = str(os.environ.get("UNREALIZED_LOSS_WARN_ABS", "") or "").strip()
    if raw:
        try:
            v = float(raw)
            return abs(v)
        except Exception:
            return 0.0
    try:
        v = float(limits.get("max_unrealized_loss_abs", 0) or 0)
    except Exception:
        v = 0.0
    if v > 0:
        return float(v) * 0.4
    return 200.0

def _maybe_alert_unrealized_loss(out_root: Path, now_ms: int, mode: str, account: dict, limits: dict) -> None:
    if str(mode).upper() != "LIVE":
        return
    try:
        unreal = float(account.get("total_unrealized_pnl", 0.0) or 0.0)
    except Exception:
        unreal = 0.0
    warn_abs = _get_unrealized_loss_warn_abs(limits if isinstance(limits, dict) else {})
    if warn_abs <= 0:
        return
    active = unreal <= -float(warn_abs)
    state_path = out_root / "unrealized_loss_warn_state.json"
    st = _read_json(state_path) or {}
    was_active = bool((st if isinstance(st, dict) else {}).get("active", False))
    last_alert_ts = _to_int((st if isinstance(st, dict) else {}).get("last_alert_ts_ms", 0), 0)
    throttle_ms = int(float(os.environ.get("UNREALIZED_LOSS_WARN_THROTTLE_SEC", "1800") or 1800) * 1000)
    should_emit = False
    if active and (not was_active):
        should_emit = True
    if active and (now_ms - last_alert_ts) >= throttle_ms:
        should_emit = True
    if (not active) and was_active:
        should_emit = True
    if should_emit:
        status = "FAIL" if active else "PASS"
        payload = {
            "ts_ms": int(now_ms),
            "kind": "unrealized_loss_warn",
            "severity": "WARNING" if active else "INFO",
            "status": status,
            "unrealized_pnl": float(unreal),
            "warn_abs": float(warn_abs),
        }
        _append_jsonl(out_root / "alerts.jsonl", payload)
    st2 = {"ts_ms": int(now_ms), "active": bool(active), "last_alert_ts_ms": int(now_ms) if should_emit else int(last_alert_ts)}
    _write_json(state_path, st2)

def _to_float(x, default: float = 0.0) -> float:
    try:
        return float(x)
    except Exception:
        return default

def _to_int(x, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return default

def _compute_account_from_position_risk(pos: list) -> dict:
    positions_count = 0
    total_notional = 0.0
    total_unrealized_pnl = 0.0
    for p in pos or []:
        if not isinstance(p, dict):
            continue
        amt = _to_float(p.get("positionAmt", 0.0), 0.0)
        if abs(amt) <= 0:
            continue
        positions_count += 1
        total_notional += abs(_to_float(p.get("notional", 0.0), 0.0))
        total_unrealized_pnl += _to_float(p.get("unRealizedProfit", 0.0), 0.0)
    return {
        "positions_count": int(positions_count),
        "total_notional": float(total_notional),
        "total_unrealized_pnl": float(total_unrealized_pnl),
    }

def _compute_income_from_history(rows: list[dict]) -> dict:
    funding = 0.0
    fees = 0.0
    realized = 0.0
    net = 0.0
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        typ = str(r.get("incomeType", "") or "").strip().upper()
        inc = _to_float(r.get("income", 0.0), 0.0)
        if typ == "FUNDING_FEE":
            funding += inc
            net += inc
        elif typ == "COMMISSION":
            fees += inc
            net += inc
        elif typ == "REALIZED_PNL":
            realized += inc
            net += inc
    return {"net_income": float(net), "funding": float(funding), "fees": float(fees), "realized_pnl": float(realized)}

def _tail_income_history(cli, start_ms: int, end_ms: int, limit: int = 1000) -> list[dict]:
    out = []
    end = int(end_ms)
    start = int(start_ms)
    while True:
        if end <= 0 or end < start:
            break
        rows = cli.get_income_history(startTime=start, endTime=end, limit=int(limit))
        if not isinstance(rows, list) or not rows:
            break
        out.extend([x for x in rows if isinstance(x, dict)])
        if len(rows) < int(limit):
            break
        min_time = None
        for r in rows:
            if not isinstance(r, dict):
                continue
            t = _to_int(r.get("time", 0), 0)
            if t <= 0:
                continue
            min_time = t if min_time is None else min(min_time, t)
        if min_time is None:
            break
        end = int(min_time) - 1
    return out

def _read_pnl_daily(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    except Exception:
        return []
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        date = str(r.get("date", "") or "").strip()
        if not date:
            continue
        out.append({"date": date, "net_income": _to_float(r.get("net_income", 0.0), 0.0)})
    return out

def _write_pnl_daily(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["date,net_income"]
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        date = str(r.get("date", "") or "").strip()
        if not date:
            continue
        net = _to_float(r.get("net_income", 0.0), 0.0)
        lines.append(f"{date},{net}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

def _upsert_daily_income(path: Path, date: str, net_income: float):
    rows = _read_pnl_daily(path)
    found = False
    for r in rows:
        if str(r.get("date", "") or "") == str(date):
            r["net_income"] = float(net_income)
            found = True
            break
    if not found:
        rows.append({"date": str(date), "net_income": float(net_income)})
    rows = sorted(rows, key=lambda x: str(x.get("date", "") or ""))
    _write_pnl_daily(path, rows)

def _sum_daily_income(path: Path) -> float:
    rows = _read_pnl_daily(path)
    return float(sum(_to_float(r.get("net_income", 0.0), 0.0) for r in rows))


def _jsonl_last_obj(path: Path):
    if not path.exists():
        return None
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            if size <= 0:
                return None
            start = max(0, size - 8192)
            f.seek(start, 0)
            data = f.read()
    except Exception:
        return None
    try:
        text = data.decode("utf-8", errors="ignore")
    except Exception:
        return None
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return None
    try:
        obj = json.loads(lines[-1])
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _read_ops_state(output_dir: str) -> dict:
    p = Path(output_dir) / "ops_state.json"
    obj = _read_json(p) or {}
    if not isinstance(obj, dict):
        obj = {}
    pause_entries = bool(obj.get("pause_entries", False))
    reason = str(obj.get("reason", "") or "").strip()
    ts_ms = None
    try:
        ts_ms = int(obj.get("ts_ms", None)) if obj.get("ts_ms", None) is not None else None
    except Exception:
        ts_ms = None
    last_reason = str(obj.get("last_reason", "") or "").strip() or None
    return {
        "pause_entries": pause_entries,
        "reason": reason if pause_entries and reason else None,
        "ts_ms": ts_ms,
        "last_reason": last_reason,
    }


def _read_ops_pause(output_dir: str) -> bool:
    return bool(_read_ops_state(output_dir).get("pause_entries", False))

def _write_ops_pause(output_dir: str, pause_entries: bool, reason: str = ""):
    p = Path(output_dir) / "ops_state.json"
    state = _read_json(p) or {}
    if not isinstance(state, dict):
        state = {}
    prev = str(state.get("reason", "") or "").strip()
    state["pause_entries"] = bool(pause_entries)
    state["ts_ms"] = int(time.time() * 1000)
    r = str(reason or "").strip()
    if pause_entries:
        if r:
            state["reason"] = r
        else:
            state.pop("reason", None)
    else:
        if prev:
            state["last_reason"] = prev
        state.pop("reason", None)
        if r:
            state["last_reason"] = r
    _write_json(p, state)


def _tail_jsonl(path: Path, *, max_bytes: int = 400_000) -> list[dict]:
    if not path.exists():
        return []
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            start = max(0, int(size) - int(max_bytes))
            f.seek(start, 0)
            data = f.read()
    except Exception:
        return []
    try:
        text = data.decode("utf-8", errors="ignore")
    except Exception:
        return []
    rows: list[dict] = []
    for ln in text.splitlines():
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
            rows.append(obj)
    return rows


def _count_consecutive_ok(rows: list[dict], *, kind: str, since_ms: int, require_n: int) -> int:
    n = 0
    for ev in reversed(rows or []):
        if not isinstance(ev, dict):
            continue
        if str(ev.get("kind", "") or "") != str(kind):
            continue
        ts = _to_int(ev.get("ts_ms", 0), 0)
        if ts < int(since_ms):
            break
        ok = ev.get("ok", None)
        if ok is True:
            n += 1
            if n >= int(require_n):
                return n
            continue
        break
    return n


def _has_recent_failure(rows: list[dict], *, kind: str, since_ms: int) -> bool:
    for ev in reversed(rows or []):
        if not isinstance(ev, dict):
            continue
        if str(ev.get("kind", "") or "") != str(kind):
            continue
        ts = _to_int(ev.get("ts_ms", 0), 0)
        if ts < int(since_ms):
            break
        ok = ev.get("ok", None)
        if ok is False:
            return True
    return False


def _auto_clear_ops_pause_if_stable(output_dir: str, *, now_ms: int, pause_entries: bool, ops_pause_reason: str | None) -> tuple[bool, str | None]:
    if not bool(pause_entries):
        return False, None
    r = str(ops_pause_reason or "").strip().lower()
    if r not in {"connectivity_failed", "api_failed", "time_skew"}:
        return True, ops_pause_reason
    out_root = Path(output_dir)
    rows = _tail_jsonl(out_root / "executor_events.jsonl", max_bytes=500_000)
    since_ms = int(now_ms) - 10 * 60 * 1000
    c_ok = _count_consecutive_ok(rows, kind="BINANCE_CONNECTIVITY", since_ms=since_ms, require_n=3)
    p_ok = _count_consecutive_ok(rows, kind="BINANCE_PRIVATE_PROBE", since_ms=since_ms, require_n=3)
    if c_ok < 3 or p_ok < 3:
        return True, ops_pause_reason
    if _has_recent_failure(rows, kind="BINANCE_CONNECTIVITY", since_ms=since_ms) or _has_recent_failure(rows, kind="BINANCE_PRIVATE_PROBE", since_ms=since_ms):
        return True, ops_pause_reason
    _write_ops_pause(output_dir, False, reason=f"auto_clear:{r}")
    _append_jsonl(
        out_root / "alerts.jsonl",
        {
            "ts_ms": int(now_ms),
            "mode": "LIVE",
            "output_dir": str(output_dir).replace("\\", "/"),
            "kind": "ops_pause_auto_cleared",
            "status": "OK",
            "reason": r,
            "evidence": {"connectivity_consecutive_ok": int(c_ok), "private_probe_consecutive_ok": int(p_ok)},
        },
    )
    return False, None

def _write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _adaptive_execute_plan_args(out_root: Path) -> tuple[list[str], dict]:
    if not _is_yes(os.environ.get("ADAPT_EXECUTE_PLAN", "0")):
        return [], {"enabled": False}

    base_max_actions = _to_int(os.environ.get("EXECUTE_PLAN_MAX_ACTIONS", 20), 20)
    base_min_notional = _to_float(os.environ.get("EXECUTE_PLAN_MIN_NOTIONAL_CHANGE", 10.0), 10.0)

    max_actions = max(1, int(base_max_actions))
    min_notional = max(0.0, float(base_min_notional))
    reasons: list[str] = []

    cost = _read_json(out_root / "cost_deviation_redline_report.json") or {}
    execq = _read_json(out_root / "exec_quality_redline_report.json") or {}

    cost_p90 = None
    try:
        stats = cost.get("stats", {}) if isinstance(cost.get("stats", {}), dict) else {}
        total = stats.get("total_cost_bps", {}) if isinstance(stats.get("total_cost_bps", {}), dict) else {}
        cost_p90 = total.get("p90", None)
        cost_p90 = float(cost_p90) if cost_p90 is not None else None
    except Exception:
        cost_p90 = None

    exec_timeout_p90 = None
    exec_err_p90 = None
    try:
        stats = execq.get("stats", {}) if isinstance(execq.get("stats", {}), dict) else {}
        t = stats.get("timeout_order_rate", {}) if isinstance(stats.get("timeout_order_rate", {}), dict) else {}
        e = stats.get("order_error_rate", {}) if isinstance(stats.get("order_error_rate", {}), dict) else {}
        exec_timeout_p90 = float(t.get("p90")) if t.get("p90") is not None else None
        exec_err_p90 = float(e.get("p90")) if e.get("p90") is not None else None
    except Exception:
        exec_timeout_p90 = None
        exec_err_p90 = None

    cost_high_p90 = _to_float(os.environ.get("ADAPT_COST_TOTAL_P90_HIGH_BPS", 10.0), 10.0)
    exec_timeout_high = _to_float(os.environ.get("ADAPT_TIMEOUT_P90_HIGH", 0.02), 0.02)
    exec_err_high = _to_float(os.environ.get("ADAPT_ORDER_ERROR_P90_HIGH", 0.01), 0.01)

    if cost_p90 is not None and float(cost_p90) > float(cost_high_p90):
        min_notional = max(min_notional, float(base_min_notional) * 2.0)
        max_actions = max(1, int(round(float(base_max_actions) * 0.6)))
        reasons.append(f"cost_total_p90_bps={float(cost_p90):.3f}>={float(cost_high_p90):.3f}")

    if exec_timeout_p90 is not None and float(exec_timeout_p90) > float(exec_timeout_high):
        min_notional = max(min_notional, float(base_min_notional) * 2.5)
        max_actions = max(1, int(round(float(base_max_actions) * 0.5)))
        reasons.append(f"timeout_p90={float(exec_timeout_p90):.6f}>={float(exec_timeout_high):.6f}")

    if exec_err_p90 is not None and float(exec_err_p90) > float(exec_err_high):
        min_notional = max(min_notional, float(base_min_notional) * 3.0)
        max_actions = max(1, int(round(float(base_max_actions) * 0.5)))
        reasons.append(f"order_error_p90={float(exec_err_p90):.6f}>={float(exec_err_high):.6f}")

    args = ["--max-actions", str(int(max_actions)), "--min-notional-change", str(float(min_notional))]
    meta = {
        "enabled": True,
        "chosen": {"max_actions": int(max_actions), "min_notional_change": float(min_notional)},
        "base": {"max_actions": int(base_max_actions), "min_notional_change": float(base_min_notional)},
        "thresholds": {"cost_total_p90_high_bps": float(cost_high_p90), "timeout_p90_high": float(exec_timeout_high), "order_error_p90_high": float(exec_err_high)},
        "observed": {"cost_total_p90_bps": cost_p90, "timeout_p90": exec_timeout_p90, "order_error_p90": exec_err_p90},
        "reasons": reasons,
        "sources": {
            "cost_deviation_redline_report": (out_root / "cost_deviation_redline_report.json").as_posix() if (out_root / "cost_deviation_redline_report.json").exists() else None,
            "exec_quality_redline_report": (out_root / "exec_quality_redline_report.json").as_posix() if (out_root / "exec_quality_redline_report.json").exists() else None,
        },
    }
    return args, meta

def _find_execution_plan_path(output_dir: str) -> Path | None:
    env_p = str(os.environ.get("EXECUTION_PLAN", "") or "").strip()
    if env_p:
        p = Path(env_p)
        if p.exists():
            return p
    out_root = Path(output_dir)
    latest = out_root / "execution_plan_latest.csv"
    if latest.exists():
        return latest
    cand = []
    try:
        cand += list(out_root.glob("execution_plan_*.csv"))
    except Exception:
        pass
    if not cand:
        return None
    cand = sorted(cand, key=lambda x: x.stat().st_mtime, reverse=True)
    return cand[0]


def _load_execution_plan(plan_path: Path) -> dict | None:
    try:
        b = plan_path.read_bytes()
    except Exception:
        return None
    try:
        rows = list(csv.DictReader(b.decode("utf-8", errors="ignore").splitlines()))
    except Exception:
        return None
    out_rows = []
    symbols = set()
    for r in rows or []:
        sym = str(r.get("Symbol", "") or "").strip()
        if not sym:
            continue
        mode = str(r.get("Mode", "") or "").strip().upper()
        if mode in {"OFF", "DISABLED", "DISABLE", "0", "FALSE", "NO", "N"}:
            continue
        try:
            weight = float(r.get("Weight", 0.0) or 0.0)
        except Exception:
            weight = 0.0
        try:
            capital = float(r.get("Capital", 0.0) or 0.0)
        except Exception:
            capital = 0.0
        try:
            lev = float(r.get("Leverage", 1.0) or 1.0)
        except Exception:
            lev = 1.0
        if capital <= 0 and weight <= 0:
            continue
        tgt_notional = float(capital) * float(lev)
        symbols.add(sym)
        out_rows.append(
            {
                "Symbol": sym,
                "Weight": weight,
                "Capital": capital,
                "Leverage": lev,
                "TargetNotional": tgt_notional,
                "MakerProbThreshold": r.get("MakerProbThreshold", ""),
                "EntryOffsetBps": r.get("EntryOffsetBps", ""),
                "FallbackOffsetBps": r.get("FallbackOffsetBps", ""),
                "AtrStopMult": r.get("AtrStopMult", ""),
                "Mode": r.get("Mode", ""),
            }
        )
    out_rows.sort(key=lambda x: float(x.get("TargetNotional", 0.0) or 0.0), reverse=True)
    return {
        "path": str(plan_path).replace("\\", "/"),
        "hash": _sha256_bytes(b),
        "rows_total": len(rows),
        "rows_active": len(out_rows),
        "symbols_active": sorted(symbols),
        "targets_top": out_rows[: min(50, len(out_rows))],
    }


def main():
    now_ms = int(time.time() * 1000)
    try:
        from tools.runtime_env import get_output_dir

        output_dir = get_output_dir()
    except Exception:
        output_dir = os.environ.get("OUTPUT_DIR", "reports")
    output_dir = str(output_dir or "reports").strip().replace("\\", "/") or "reports"
    mode = str(os.environ.get("EXECUTOR_MODE", os.environ.get("EXECUTION_MODE", "dry_run")) or "dry_run").strip().upper()
    _guard_phasee_env_consistency(output_dir)

    policy_path = Path(str(os.environ.get("RISK_POLICY_PATH", "configs/risk_policy.json") or "configs/risk_policy.json").strip())
    policy_text = policy_path.read_text(encoding="utf-8") if policy_path.exists() else "{}"
    policy_hash = _sha256_text(policy_text)
    try:
        policy = json.loads(policy_text)
    except Exception:
        policy = {}
    if not isinstance(policy, dict):
        policy = {}
    rules = policy.get("rules", {}) if isinstance(policy.get("rules", {}), dict) else {}
    limits = policy.get("limits", {}) if isinstance(policy.get("limits", {}), dict) else {}

    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    connectivity = {}
    try:
        argv = [sys.executable, "-m", "tools.binance_connectivity_check", "--output-dir", output_dir]
        if _is_yes(os.environ.get("BINANCE_TESTNET")):
            argv.append("--testnet")
        try:
            timeout_sec = float(os.environ.get("BINANCE_CONNECTIVITY_TIMEOUT_SEC", "8.0") or 8.0)
        except Exception:
            timeout_sec = 8.0
        p = subprocess.run(argv, cwd=str(_repo_root()), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout_sec)
        connectivity = json.loads(p.stdout) if p.stdout else {}
        if not isinstance(connectivity, dict):
            connectivity = {}
        connectivity["returncode"] = int(p.returncode)
        connectivity["timeout_sec"] = timeout_sec
    except subprocess.TimeoutExpired as e:
        try:
            timeout_sec = float(os.environ.get("BINANCE_CONNECTIVITY_TIMEOUT_SEC", "8.0") or 8.0)
        except Exception:
            timeout_sec = 8.0
        connectivity = {"ok": False, "error": "connectivity_check_timeout", "returncode": 2, "timeout_sec": timeout_sec, "stdout": (e.stdout or "")[:4000]}
    except Exception as e:
        connectivity = {"ok": False, "error": str(e), "returncode": 2}

    failed_categories: list[str] = []
    try:
        for r in (connectivity.get("results", []) or []):
            if not isinstance(r, dict):
                continue
            if bool(r.get("ok", True)):
                continue
            cls = r.get("class", {}) if isinstance(r.get("class", {}), dict) else {}
            cat = str(cls.get("category", "") or "").strip().upper()
            if cat:
                failed_categories.append(cat)
    except Exception:
        failed_categories = []

    server_ms = 0
    server_local_ms = None
    time_skew_failed = False
    ops_state = _read_ops_state(output_dir)
    pause_entries = bool(ops_state.get("pause_entries", False))
    ops_pause_reason = ops_state.get("reason", None)
    api_probe = {}
    api_effective_action = ""
    conn_effective_action = ""
    conn_failures = []
    if str(mode).upper() == "LIVE":
        try:
            probes = list(connectivity.get("results", []) or [])
            for want in ["time", "exchange_info"]:
                for r in probes:
                    if not (isinstance(r, dict) and str(r.get("probe", "") or "") == want):
                        continue
                    sample = r.get("sample", {}) if isinstance(r.get("sample", {}), dict) else {}
                    server_ms = int(sample.get("serverTime", 0) or 0)
                    if server_ms > 0 and server_local_ms is None:
                        try:
                            server_local_ms = int(sample.get("localTime", 0) or 0) or None
                        except Exception:
                            server_local_ms = None
                    if server_ms > 0:
                        break
                if server_ms > 0:
                    break
        except Exception:
            server_ms = 0
        if server_ms > 0:
            skew_base_ms = int(server_local_ms) if isinstance(server_local_ms, int) and server_local_ms > 0 else int(now_ms)
            skew_ms = int(server_ms) - int(skew_base_ms)
            warn_ms = _to_int(rules.get("time_skew_warn_ms", 500), 500)
            only_reduce_raw = rules.get("time_skew_only_reduce_ms", None)
            halt_raw = rules.get("time_skew_halt_ms", None)
            if only_reduce_raw is None and halt_raw is None:
                lim = int(rules.get("time_skew_max_ms", 1500) or 1500)
                if abs(int(skew_ms)) > int(lim):
                    time_skew_failed = True
                    action = str(rules.get("time_skew_action", "HALT") or "HALT").upper()
                    if action == "HALT":
                        raise SystemExit(f"Time skew too large (HALT): skew_ms={skew_ms} limit_ms={lim}")
                    if action == "ONLY_REDUCE":
                        _write_ops_pause(output_dir, True, reason="time_skew")
                        pause_entries = True
                        ops_pause_reason = "time_skew"
            else:
                only_reduce_ms = _to_int(only_reduce_raw, 900)
                halt_ms = _to_int(halt_raw, _to_int(rules.get("time_skew_max_ms", 1500), 1500))
                if abs(int(skew_ms)) > int(halt_ms):
                    time_skew_failed = True
                    raise SystemExit(f"Time skew too large (HALT): skew_ms={skew_ms} limit_ms={halt_ms}")
                if abs(int(skew_ms)) > int(only_reduce_ms):
                    time_skew_failed = True
                    _write_ops_pause(output_dir, True, reason="time_skew")
                    pause_entries = True
                    ops_pause_reason = "time_skew"
                elif abs(int(skew_ms)) > int(warn_ms):
                    _append_jsonl(
                        out_root / "alerts.jsonl",
                        {
                            "ts_ms": now_ms,
                            "mode": mode,
                            "output_dir": output_dir,
                            "kind": "time_skew_warn",
                            "skew_ms": int(skew_ms),
                            "warn_ms": int(warn_ms),
                            "only_reduce_ms": int(only_reduce_ms),
                            "halt_ms": int(halt_ms),
                        },
                    )

        ok_conn = bool(connectivity.get("ok", True))
        if not ok_conn:
            cat_actions = rules.get("connectivity_category_actions", {}) if isinstance(rules.get("connectivity_category_actions", {}), dict) else {}
            action = ""
            for cat in failed_categories:
                a = str(cat_actions.get(cat, "") or "").strip().upper()
                if not a:
                    continue
                if a == "HALT":
                    action = "HALT"
                    break
                if not action:
                    action = a
            if not action:
                action = str(rules.get("connectivity_failed_action", "ONLY_REDUCE") or "ONLY_REDUCE").upper()
            conn_effective_action = action
            if action == "HALT":
                raise SystemExit("Connectivity failed (HALT)")
            if action == "ONLY_REDUCE":
                _write_ops_pause(output_dir, True, reason="connectivity_failed")
                pause_entries = True
                ops_pause_reason = "connectivity_failed"

        api_probe = {}
        try:
            argv = [sys.executable, "-m", "tools.binance_private_probe", "--output-dir", output_dir]
            if _is_yes(os.environ.get("BINANCE_TESTNET")):
                argv.append("--testnet")
            try:
                api_timeout_sec = float(os.environ.get("BINANCE_API_PROBE_TIMEOUT_SEC", "8.0") or 8.0)
            except Exception:
                api_timeout_sec = 8.0
            try:
                probe_retries = int(str(os.environ.get("BINANCE_API_PROBE_RETRY", "0") or "0").strip() or "0")
            except Exception:
                probe_retries = 0
            try:
                probe_retry_sleep_sec = float(str(os.environ.get("BINANCE_API_PROBE_RETRY_SLEEP_SEC", "0.2") or "0.2").strip() or "0.2")
            except Exception:
                probe_retry_sleep_sec = 0.2

            p = subprocess.run(argv, cwd=str(_repo_root()), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=api_timeout_sec)
            last_rc = int(p.returncode)
            stdout = str(p.stdout or "")
            if int(p.returncode) != 0:
                api_probe = _normalize_api_probe_from_subprocess(stdout, int(p.returncode), api_timeout_sec)
            else:
                obj = _try_parse_json_obj(stdout)
                api_probe = obj if obj is not None else {"ok": False, "error": (stdout.strip() or "api_probe_invalid_json")[:4000]}
            if probe_retries > 0 and isinstance(api_probe, dict) and (not bool(api_probe.get("ok", True))):
                try:
                    time.sleep(max(0.0, float(probe_retry_sleep_sec)))
                except Exception:
                    pass
                try:
                    p2 = subprocess.run(argv, cwd=str(_repo_root()), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=api_timeout_sec)
                    last_rc = int(p2.returncode)
                    stdout2 = str(p2.stdout or "")
                    if int(p2.returncode) == 0:
                        obj2 = _try_parse_json_obj(stdout2)
                        api_probe = obj2 if obj2 is not None else {"ok": False, "error": (stdout2.strip() or "api_probe_invalid_json")[:4000]}
                    else:
                        api_probe = _normalize_api_probe_from_subprocess(stdout2, int(p2.returncode), api_timeout_sec)
                except subprocess.TimeoutExpired as e2:
                    last_rc = 2
                    api_probe = {"ok": False, "error": "api_probe_timeout", "returncode": 2, "stdout": (e2.stdout or "")[:4000]}
                except Exception as e2:
                    last_rc = 2
                    api_probe = {"ok": False, "error": str(e2), "returncode": 2}
            if not isinstance(api_probe, dict):
                api_probe = {"ok": False, "error": "api_probe_invalid_type"}
            api_probe["returncode"] = int(last_rc)
            api_probe["timeout_sec"] = api_timeout_sec
        except subprocess.TimeoutExpired as e:
            api_probe = {"ok": False, "error": "api_probe_timeout", "returncode": 2, "stdout": (e.stdout or "")[:4000]}
        except Exception as e:
            api_probe = {"ok": False, "error": str(e), "returncode": 2}

        ok_api = bool(api_probe.get("ok", True))
        if not ok_api:
            if str(api_probe.get("kind", "") or "") != "BINANCE_PRIVATE_PROBE":
                testnet = _is_yes(os.environ.get("BINANCE_TESTNET"))
                base_url = str(os.environ.get("BINANCE_TESTNET_BASE_URL", "https://testnet.binancefuture.com") or "").strip() or "https://testnet.binancefuture.com"
                try:
                    timeout_sec = float(api_probe.get("timeout_sec", 8.0) or 8.0)
                except Exception:
                    timeout_sec = 8.0
                _append_jsonl(
                    Path(output_dir) / "executor_events.jsonl",
                    {
                        "ts_ms": int(time.time() * 1000),
                        "kind": "BINANCE_PRIVATE_PROBE",
                        "output_dir": str(output_dir).replace("\\", "/"),
                        "testnet": bool(testnet),
                        "base_url": base_url if testnet else "",
                        "ok": False,
                        "positions_ok": None,
                        "open_orders_ok": None,
                        "positions_error": "",
                        "open_orders_error": "",
                        "results": [],
                        "error": str(api_probe.get("error", "") or "")[:4000],
                        "returncode": int(api_probe.get("returncode", 2) or 2),
                        "timeout_sec": float(timeout_sec),
                        "stdout_head": str(api_probe.get("stdout", "") or "")[:1200],
                        "synthetic": True,
                    },
                )
        if not ok_api:
            api_category_actions = (
                rules.get("api_category_actions", {}) if isinstance(rules.get("api_category_actions", {}), dict) else {}
            )
            api_fail_categories: list[str] = []
            try:
                for r in (api_probe.get("results", []) or []):
                    if not isinstance(r, dict):
                        continue
                    if bool(r.get("ok", False)):
                        continue
                    cls = r.get("class", {}) if isinstance(r.get("class", {}), dict) else {}
                    cat = str(cls.get("category", "") or "").strip().upper()
                    if cat:
                        api_fail_categories.append(cat)
            except Exception:
                api_fail_categories = []

            action = ""
            for cat in api_fail_categories:
                a = str(api_category_actions.get(cat, "") or "").strip().upper()
                if a:
                    action = a
                    if action == "HALT":
                        break
            if not action:
                if "FORCED" in api_fail_categories:
                    action = "ONLY_REDUCE"
            if not action:
                action = str(rules.get("api_fetch_failed_action", "ONLY_REDUCE") or "ONLY_REDUCE").upper()
            api_effective_action = action
            if action == "HALT":
                raise SystemExit("API fetch failed (HALT)")
            if action == "ONLY_REDUCE":
                _write_ops_pause(output_dir, True, reason="api_failed")
                pause_entries = True
                ops_pause_reason = "api_failed"
        pause_entries, ops_pause_reason = _auto_clear_ops_pause_if_stable(
            output_dir, now_ms=now_ms, pause_entries=pause_entries, ops_pause_reason=ops_pause_reason
        )
    risk_mode = "ONLY_REDUCE" if pause_entries else "NORMAL"
    plan_path = _find_execution_plan_path(output_dir)
    plan = _load_execution_plan(plan_path) if plan_path else None
    prev_oms = _read_json(Path(output_dir) / "oms_state.json") or {}
    skew_base_ms = int(server_local_ms) if isinstance(server_local_ms, int) and server_local_ms > 0 else int(now_ms)
    public_skew_ms = (int(server_ms) - int(skew_base_ms)) if str(mode).upper() == "LIVE" and server_ms > 0 else None
    private_skew_ms = None
    if str(mode).upper() == "LIVE" and isinstance(api_probe, dict):
        try:
            v = api_probe.get("time_offset_ms", None)
            if v is not None:
                private_skew_ms = int(float(v))
        except Exception:
            private_skew_ms = None
    effective_skew_ms = public_skew_ms if public_skew_ms is not None else private_skew_ms
    skew_source = "public_connectivity" if public_skew_ms is not None else ("private_api_probe" if private_skew_ms is not None else None)
    health = {
        "ts_ms": now_ms,
        "mode": mode,
        "output_dir": output_dir,
        "pause_entries": pause_entries,
        "ops_pause_reason": ops_pause_reason,
        "policy_path": str(policy_path).replace("\\", "/"),
        "policy_hash": policy_hash,
        "connectivity": dict(connectivity, failed_categories=failed_categories, action=conn_effective_action if conn_effective_action else None),
        "time": {
            "exchange_skew_ms": effective_skew_ms,
            "exchange_skew_ms_public": public_skew_ms,
            "exchange_skew_ms_private": private_skew_ms,
            "exchange_skew_source": skew_source,
        },
        "api": {
            "open_orders_error": str(api_probe.get("open_orders_error", "") or "") if isinstance(api_probe, dict) else "",
            "positions_error": str(api_probe.get("positions_error", "") or "") if isinstance(api_probe, dict) else "",
            "action": api_effective_action if api_effective_action else None,
            "probe": api_probe if isinstance(api_probe, dict) and api_probe else None,
        },
    }
    (out_root / "healthcheck.json").write_text(json.dumps(health, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        time_skew_warn_ms = int(float(rules.get("time_skew_warn_ms", 500) or 500))
    except Exception:
        time_skew_warn_ms = 500
    try:
        time_skew_only_reduce_ms = int(float(rules.get("time_skew_only_reduce_ms", 900) or 900))
    except Exception:
        time_skew_only_reduce_ms = 900
    try:
        time_skew_halt_ms = int(float(rules.get("time_skew_halt_ms", rules.get("time_skew_max_ms", 1500) or 1500) or 1500))
    except Exception:
        time_skew_halt_ms = 1500
    _append_jsonl(
        out_root / "executor_events.jsonl",
        {
            "ts_ms": now_ms,
            "mode": mode,
            "output_dir": output_dir,
            "kind": "TIME_SKEW_SAMPLE",
            "exchange_skew_ms": effective_skew_ms,
            "exchange_skew_ms_public": public_skew_ms,
            "exchange_skew_ms_private": private_skew_ms,
            "exchange_skew_source": skew_source,
            "time_local_ms": skew_base_ms,
            "time_server_ms": int(server_ms) if server_ms > 0 else None,
            "time_skew_warn_ms": time_skew_warn_ms,
            "time_skew_only_reduce_ms": time_skew_only_reduce_ms,
            "time_skew_halt_ms": time_skew_halt_ms,
        },
    )
    _append_jsonl(
        out_root / "executor_events.jsonl",
        {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "kind": "EXECUTOR_START", "pause_entries": pause_entries},
    )
    if plan and isinstance(plan, dict):
        _append_jsonl(
            out_root / "executor_events.jsonl",
            {
                "ts_ms": now_ms,
                "mode": mode,
                "output_dir": output_dir,
                "kind": "PLAN_LOADED",
                "plan_path": plan.get("path"),
                "plan_hash": plan.get("hash"),
                "rows_total": plan.get("rows_total"),
                "rows_active": plan.get("rows_active"),
                "symbols_active": len(plan.get("symbols_active") or []),
            },
        )

    recon_ok = None
    recon_severity = "UNKNOWN"
    recon_counts = {"open_orders": 0, "positions": 0}
    recon_diffs: list[str] = []
    recon_probe_kind = str(api_probe.get("kind", "") or "") if isinstance(api_probe, dict) else ""
    if str(mode).upper() != "LIVE":
        recon_ok = True
        recon_severity = "OK"
    elif isinstance(api_probe, dict):
        oo_ok = api_probe.get("open_orders_ok", None)
        pos_ok = api_probe.get("positions_ok", None)
        if oo_ok is False:
            recon_diffs.append("open_orders_unreadable")
        if pos_ok is False:
            recon_diffs.append("positions_unreadable")
        if recon_probe_kind == "BINANCE_PRIVATE_PROBE":
            for r in (api_probe.get("results", []) or []):
                if not isinstance(r, dict):
                    continue
                probe = str(r.get("probe", "") or "")
                sample = r.get("sample", {}) if isinstance(r.get("sample", {}), dict) else {}
                if probe == "open_orders":
                    try:
                        recon_counts["open_orders"] = int(sample.get("len", 0) or 0)
                    except Exception:
                        pass
                if probe == "positions":
                    try:
                        recon_counts["positions"] = int(sample.get("len", 0) or 0)
                    except Exception:
                        pass
            if api_probe.get("ok", None) is not None:
                recon_ok = bool(api_probe.get("ok", False))
            else:
                recon_ok = bool(oo_ok is True and pos_ok is True)
        else:
            recon_ok = bool(api_probe.get("ok", False))
        recon_severity = "OK" if recon_ok else "FAIL"
    else:
        recon_ok = False
        recon_severity = "FAIL"
        recon_diffs.append("missing_api_probe")

    recon = {
        "ts_ms": now_ms,
        "mode": mode,
        "output_dir": output_dir,
        "ok": recon_ok,
        "severity": recon_severity,
        "counts": recon_counts,
        "diffs": recon_diffs,
        "probe_kind": recon_probe_kind or None,
    }
    _append_jsonl(out_root / "reconciliation_report.jsonl", recon)

    conn_failed = str(mode).upper() == "LIVE" and (not bool(connectivity.get("ok", True)))
    api_failed = str(mode).upper() == "LIVE" and (isinstance(api_probe, dict) and (not bool(api_probe.get("ok", True))))
    if conn_failed and isinstance(connectivity, dict):
        for r in (connectivity.get("results", []) or []):
            if not isinstance(r, dict):
                continue
            if bool(r.get("ok", False)):
                continue
            cls = r.get("class", {}) if isinstance(r.get("class", {}), dict) else {}
            conn_failures.append(
                {
                    "probe": str(r.get("probe", "") or ""),
                    "category": str(cls.get("category", "") or ""),
                    "hint": str(cls.get("hint", "") or "")[:300],
                    "error": str(r.get("error", "") or "")[:500],
                }
            )
        if isinstance(health.get("connectivity", {}), dict):
            health["connectivity"]["failures"] = conn_failures
            health["connectivity"]["failure_summary"] = ",".join(
                [f"{x.get('probe','')}:{x.get('category','')}" for x in conn_failures if isinstance(x, dict)]
            )[:500]
        (out_root / "healthcheck.json").write_text(json.dumps(health, ensure_ascii=False, indent=2), encoding="utf-8")
    api_failures = []
    if api_failed and isinstance(api_probe, dict):
        for r in (api_probe.get("results", []) or []):
            if not isinstance(r, dict):
                continue
            if bool(r.get("ok", False)):
                continue
            cls = r.get("class", {}) if isinstance(r.get("class", {}), dict) else {}
            api_failures.append(
                {
                    "probe": str(r.get("probe", "") or ""),
                    "category": str(cls.get("category", "") or ""),
                    "hint": str(cls.get("hint", "") or "")[:300],
                    "error": str(r.get("error", "") or "")[:500],
                }
            )
        if isinstance(health.get("api", {}), dict):
            health["api"]["failures"] = api_failures
            health["api"]["failure_summary"] = ",".join(
                [f"{x.get('probe','')}:{x.get('category','')}" for x in api_failures if isinstance(x, dict)]
            )[:500]
        (out_root / "healthcheck.json").write_text(json.dumps(health, ensure_ascii=False, indent=2), encoding="utf-8")

    conn_primary_category = ""
    if conn_failed:
        for x in conn_failures:
            if not isinstance(x, dict):
                continue
            cat = str(x.get("category", "") or "").strip().upper()
            if cat:
                conn_primary_category = cat
                break

    api_primary_category = ""
    if api_failed:
        for x in api_failures:
            if not isinstance(x, dict):
                continue
            cat = str(x.get("category", "") or "").strip().upper()
            if cat:
                api_primary_category = cat
                break
        if not api_primary_category and isinstance(api_probe, dict):
            api_primary_category = _api_probe_fallback_category(api_probe)

    reason_code = "OK"
    reason_detail: dict = {}
    if time_skew_failed and pause_entries:
        risk_reason = "time_skew"
        reason_code = "TIME_SKEW"
    elif conn_failed and pause_entries:
        risk_reason = f"connectivity_failed:{conn_primary_category}" if conn_primary_category else "connectivity_failed"
        reason_code = "CONNECTIVITY_FAILED"
        if conn_primary_category:
            reason_detail = {"category": conn_primary_category}
    elif api_failed and pause_entries:
        risk_reason = f"api_fetch_failed:{api_primary_category}" if api_primary_category else "api_fetch_failed"
        reason_code = "API_FETCH_FAILED"
        if api_primary_category:
            reason_detail = {"category": api_primary_category}
    else:
        if pause_entries:
            r = str(ops_pause_reason or "").strip()
            risk_reason = f"ops_pause:{r}" if r else "ops_pause"
            parsed = _parse_ops_pause_reason(r)
            reason_code = str(parsed.get("reason_code", "OPS_PAUSE") or "OPS_PAUSE")
            reason_detail = parsed.get("reason_detail", {}) if isinstance(parsed.get("reason_detail", {}), dict) else {}
        else:
            risk_reason = "ok"
    risk = {
        "ts_ms": now_ms,
        "mode": mode,
        "output_dir": output_dir,
        "new_mode": risk_mode,
        "reason": risk_reason,
        "reason_code": reason_code,
        "reason_detail": reason_detail,
    }
    if conn_failed:
        risk["connectivity_failure"] = {
            "summary": (health.get("connectivity", {}) or {}).get("failure_summary", ""),
            "action": conn_effective_action if conn_effective_action else None,
            "failures": conn_failures,
        }
    if api_failed:
        probe_error = str(api_probe.get("error", "") or "") if isinstance(api_probe, dict) else ""
        probe_stdout_head = str(api_probe.get("stdout", "") or "") if isinstance(api_probe, dict) else ""
        risk["api_failure"] = {
            "summary": (health.get("api", {}) or {}).get("failure_summary", ""),
            "action": api_effective_action if api_effective_action else None,
            "failures": api_failures,
            "probe_error": probe_error[:1200],
            "probe_returncode": int(api_probe.get("returncode", 0) or 0) if isinstance(api_probe, dict) else 0,
            "probe_stdout_head": probe_stdout_head[:1200],
        }
    last_risk = _jsonl_last_obj(out_root / "risk_events.jsonl")
    last_mode = str((last_risk or {}).get("new_mode", "")).upper() if isinstance(last_risk, dict) else ""
    last_reason = str((last_risk or {}).get("reason", "") or "") if isinstance(last_risk, dict) else ""
    if last_mode:
        risk["prev_mode"] = last_mode
    if last_reason:
        risk["prev_reason"] = last_reason[:4000]
    if (str(risk_mode).upper() != last_mode) or (str(risk_reason) != str(last_reason)):
        _append_jsonl(out_root / "risk_events.jsonl", risk)
        _append_jsonl(
            out_root / "executor_events.jsonl",
            {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "kind": "RISK_MODE_CHANGED", "new_mode": risk_mode, "reason": risk_reason},
        )

    account = {"positions_count": 0, "total_notional": 0.0, "total_unrealized_pnl": 0.0}
    income_24h = {"net_income": 0.0, "funding": 0.0, "fees": 0.0}
    today_income = {"net_income": 0.0}
    income_since_start = {"net_income": 0.0}
    if str(mode).upper() == "LIVE":
        try:
            from binance.cm_futures import CMFutures
            from binance.um_futures import UMFutures
            try:
                from tools.binance_secrets import load_binance_key_secret
            except Exception:
                from binance_secrets import load_binance_key_secret

            key, secret = load_binance_key_secret()
            testnet = _is_yes(os.environ.get("BINANCE_TESTNET"))
            base_url = (
                str(os.environ.get("BINANCE_TESTNET_BASE_URL", "https://testnet.binancefuture.com") or "").strip() or "https://testnet.binancefuture.com"
            ) if testnet else None
            flavor = str(os.environ.get("BINANCE_FUTURES_FLAVOR", "UM") or "UM").strip().upper()
            is_cm = flavor in {"CM", "COIN", "COINM", "COIN-M"}
            cls = CMFutures if is_cm else UMFutures
            cli = cls(key=key, secret=secret, base_url=base_url) if base_url else cls(key=key, secret=secret)

            pos = cli.get_position_risk()
            account = _compute_account_from_position_risk(pos if isinstance(pos, list) else [])

            end_ms = int(now_ms)
            start_24h = end_ms - 24 * 3600 * 1000
            rows_24h = _tail_income_history(cli, start_24h, end_ms)
            inc24 = _compute_income_from_history(rows_24h)
            income_24h = {"net_income": float(inc24.get("net_income", 0.0)), "funding": float(inc24.get("funding", 0.0)), "fees": float(inc24.get("fees", 0.0))}

            t = time.gmtime(end_ms / 1000)
            day0 = int(calendar.timegm((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0))) * 1000
            rows_today = _tail_income_history(cli, day0, end_ms)
            inc_today = _compute_income_from_history(rows_today)
            today_income = {"net_income": float(inc_today.get("net_income", 0.0))}

            try:
                from tools.income_fetcher import fetch_income_incremental

                res = fetch_income_incremental(cli, output_dir=output_dir, end_ms=end_ms, lookback_days=14)
                if isinstance(res, dict):
                    _append_jsonl(
                        out_root / "executor_events.jsonl",
                        {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "kind": "INCOME_EVENTS_UPDATED", "result": res},
                    )
            except Exception as e:
                _append_jsonl(
                    out_root / "executor_events.jsonl",
                    {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "kind": "INCOME_EVENTS_UPDATE_FAILED", "error": str(e)[:800]},
                )
        except BaseException as e:
            _append_jsonl(
                out_root / "executor_events.jsonl",
                {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "kind": "PNL_SNAPSHOT_FETCH_FAILED", "error": str(e)[:800]},
            )

    _maybe_alert_unrealized_loss(out_root, now_ms, mode, account, limits)

    _append_jsonl(
        out_root / "executor_events.jsonl",
        {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "kind": "RECON_WRITTEN", "severity": str(recon.get("severity", "")).upper()},
    )

    daily_path = out_root / "live_pnl_daily.csv"
    date = time.strftime("%Y-%m-%d", time.gmtime(now_ms / 1000))
    if isinstance(today_income, dict) and "net_income" in today_income:
        _upsert_daily_income(daily_path, date, _to_float(today_income.get("net_income", 0.0), 0.0))
    elif not daily_path.exists():
        _write_pnl_daily(daily_path, [{"date": date, "net_income": 0.0}])

    income_since_start = {"net_income": _sum_daily_income(daily_path)}
    snap = {
        "ts_ms": now_ms,
        "mode": mode,
        "output_dir": output_dir,
        "account": account,
        "income_24h": income_24h,
        "income_since_start": income_since_start,
        "today_income": today_income,
    }
    _append_jsonl(out_root / "live_pnl_snapshot.jsonl", snap)
    _append_jsonl(
        out_root / "executor_events.jsonl",
        {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "kind": "SNAPSHOT_WRITTEN"},
    )
    oms_state = {
        "ts_ms": now_ms,
        "mode": mode,
        "output_dir": output_dir,
        "pause_entries": pause_entries,
        "ops_pause_reason": ops_pause_reason,
        "risk_mode": risk_mode,
        "policy_path": str(policy_path).replace("\\", "/"),
        "policy_hash": policy_hash,
        "last_snapshot_ts_ms": now_ms,
        "last_recon_severity": str(recon.get("severity", "")).upper(),
        "execution_plan": plan,
        "execution_plan_apply": prev_oms.get("execution_plan_apply", None),
    }
    _write_json(out_root / "oms_state.json", oms_state)

    if _is_yes(os.environ.get("APPLY_EXECUTION_PLAN")):
        plan_hash = str((plan or {}).get("hash") or "")
        last_apply = prev_oms.get("execution_plan_apply", {}) if isinstance(prev_oms.get("execution_plan_apply", {}), dict) else {}
        last_hash = str(last_apply.get("plan_hash") or "")
        last_ts = int(last_apply.get("ts_ms", 0) or 0)
        min_interval_ms = int(float(os.environ.get("APPLY_PLAN_MIN_INTERVAL_SEC", "300") or 300) * 1000)
        skip_apply = False
        if plan_hash and last_hash and plan_hash == last_hash and (now_ms - last_ts) < min_interval_ms:
            skip_apply = True
        if skip_apply:
            _append_jsonl(
                out_root / "executor_events.jsonl",
                {
                    "ts_ms": int(time.time() * 1000),
                    "mode": mode,
                    "output_dir": output_dir,
                    "kind": "PLAN_EXECUTOR_SKIPPED",
                    "reason": "cooldown_same_plan_hash",
                    "plan_hash": plan_hash,
                    "last_ts_ms": last_ts,
                    "min_interval_ms": min_interval_ms,
                },
            )
        else:
            confirm_exec_plan = _is_yes(os.environ.get("CONFIRM_EXECUTE_PLAN"))
            confirm_pause_override = _is_yes(os.environ.get("CONFIRM_PAUSE_ENTRIES_OVERRIDE"))
            confirmed = confirm_exec_plan or _is_yes(os.environ.get("CONFIRM_LIVE"))
            argv = [sys.executable, "-m", "tools.execute_plan", "--output-dir", output_dir]
            if _is_yes(os.environ.get("BINANCE_TESTNET")):
                argv.append("--testnet")
            adapt_args, adapt_meta = _adaptive_execute_plan_args(out_root)
            if adapt_meta.get("enabled") is True:
                argv += adapt_args
                _append_jsonl(
                    out_root / "executor_events.jsonl",
                    {
                        "ts_ms": int(time.time() * 1000),
                        "mode": mode,
                        "output_dir": output_dir,
                        "kind": "PLAN_EXECUTOR_ADAPTIVE_PARAMS",
                        "meta": adapt_meta,
                    },
                )
            if confirm_exec_plan:
                argv.append("--no-require-decision-bundle-go")
                _append_jsonl(
                    out_root / "executor_events.jsonl",
                    {
                        "ts_ms": int(time.time() * 1000),
                        "mode": mode,
                        "output_dir": output_dir,
                        "kind": "PLAN_EXECUTOR_OVERRIDE",
                        "reason": "confirm_execute_plan",
                    },
                )
            if pause_entries and mode not in {"DRY_RUN", "OFF"}:
                if confirm_pause_override:
                    _append_jsonl(
                        out_root / "executor_events.jsonl",
                        {
                            "ts_ms": int(time.time() * 1000),
                            "mode": mode,
                            "output_dir": output_dir,
                            "kind": "PLAN_EXECUTOR_OVERRIDE",
                            "reason": "pause_entries_override",
                        },
                    )
                else:
                    _append_jsonl(
                        out_root / "executor_events.jsonl",
                        {
                            "ts_ms": int(time.time() * 1000),
                            "mode": mode,
                            "output_dir": output_dir,
                            "kind": "PLAN_EXECUTOR_FORCED_DRY_RUN",
                            "reason": "pause_entries=true",
                        },
                    )
            if mode in {"DRY_RUN", "OFF"} or (not confirmed) or (pause_entries and (not confirm_pause_override)):
                argv.append("--dry-run")
            env = dict(os.environ)
            if not str(env.get("PRODUCER_ID", "") or "").strip():
                env["PRODUCER_ID"] = "run_executor"
            if not str(env.get("PRODUCER_RUN_ID", "") or "").strip():
                env["PRODUCER_RUN_ID"] = f"exec_{int(time.time() * 1000)}_{int(os.getpid())}_{str(plan_hash or '')[:8]}"
            p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
            _append_jsonl(
                out_root / "executor_events.jsonl",
                {
                    "ts_ms": int(time.time() * 1000),
                    "mode": mode,
                    "output_dir": output_dir,
                    "kind": "PLAN_EXECUTOR_RUN",
                    "returncode": int(p.returncode),
                    "cmd": " ".join(argv),
                    "out_tail": (p.stdout or "")[-1200:],
                },
            )
            if p.returncode != 0:
                out_tail = (p.stdout or "")[-4000:]
                if "--dry-run" in argv:
                    _append_jsonl(
                        out_root / "executor_events.jsonl",
                        {
                            "ts_ms": int(time.time() * 1000),
                            "mode": mode,
                            "output_dir": output_dir,
                            "kind": "PLAN_EXECUTOR_FAILED",
                            "status": "WARN",
                            "reason": "dry_run_failed",
                            "returncode": int(p.returncode),
                            "cmd": " ".join(argv),
                            "out_tail": out_tail[-1200:],
                        },
                    )
                elif "DECISION_BUNDLE BLOCK:" in out_tail:
                    _append_jsonl(
                        out_root / "executor_events.jsonl",
                        {
                            "ts_ms": int(time.time() * 1000),
                            "mode": mode,
                            "output_dir": output_dir,
                            "kind": "PLAN_EXECUTOR_BLOCKED",
                            "status": "SKIP",
                            "reason": "decision_bundle_block",
                            "returncode": int(p.returncode),
                            "cmd": " ".join(argv),
                            "out_tail": out_tail[-1200:],
                        },
                    )
                else:
                    raise SystemExit(int(p.returncode))

    try:
        p = subprocess.run(
            [sys.executable, "-m", "tools.m5_exec_quality_report", "--output-dir", output_dir],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        _append_jsonl(
            out_root / "executor_events.jsonl",
            {
                "ts_ms": int(time.time() * 1000),
                "mode": mode,
                "output_dir": output_dir,
                "kind": "M5_EXEC_QUALITY_REPORT_RUN",
                "returncode": int(p.returncode),
                "out_tail": (p.stdout or "")[-1200:],
            },
        )
    except Exception:
        pass

    try:
        p = subprocess.run(
            [sys.executable, "-m", "tools.action_quality_report", "--output-dir", output_dir],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        _append_jsonl(
            out_root / "executor_events.jsonl",
            {
                "ts_ms": int(time.time() * 1000),
                "mode": mode,
                "output_dir": output_dir,
                "kind": "ACTION_QUALITY_REPORT_RUN",
                "returncode": int(p.returncode),
                "out_tail": (p.stdout or "")[-1200:],
            },
        )
    except Exception:
        pass

    _append_jsonl(
        out_root / "executor_events.jsonl",
        {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "kind": "EXECUTOR_END", "status": "OK"},
    )

    print("EXECUTOR OK")


if __name__ == "__main__":
    main()
