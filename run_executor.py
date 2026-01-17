import hashlib
import json
import os
import subprocess
import sys
import time
import csv
from pathlib import Path


def _sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()

def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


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


def _read_ops_pause(output_dir: str) -> bool:
    p = Path(output_dir) / "ops_state.json"
    if not p.exists():
        return False
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return False
    if not isinstance(obj, dict):
        return False
    return bool(obj.get("pause_entries", False))

def _write_ops_pause(output_dir: str, pause_entries: bool):
    p = Path(output_dir) / "ops_state.json"
    state = _read_json(p) or {}
    if not isinstance(state, dict):
        state = {}
    state["pause_entries"] = bool(pause_entries)
    state["ts_ms"] = int(time.time() * 1000)
    _write_json(p, state)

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

def _find_execution_plan_path(output_dir: str) -> Path | None:
    env_p = str(os.environ.get("EXECUTION_PLAN", "") or "").strip()
    if env_p:
        p = Path(env_p)
        if p.exists():
            return p
    out_root = Path(output_dir)
    cand = []
    try:
        cand += list(out_root.glob("execution_plan_*.csv"))
    except Exception:
        pass
    try:
        cand += list(Path("reports").glob("execution_plan_*.csv"))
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
    output_dir = os.environ.get("OUTPUT_DIR", "reports").replace("\\", "/")
    mode = os.environ.get("EXECUTOR_MODE", os.environ.get("EXECUTION_MODE", "dry_run")).upper()

    policy_path = Path("configs/risk_policy.json")
    policy_text = policy_path.read_text(encoding="utf-8") if policy_path.exists() else "{}"
    policy_hash = _sha256_text(policy_text)
    try:
        policy = json.loads(policy_text)
    except Exception:
        policy = {}
    if not isinstance(policy, dict):
        policy = {}
    rules = policy.get("rules", {}) if isinstance(policy.get("rules", {}), dict) else {}

    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    connectivity = {}
    try:
        argv = [sys.executable, str(Path("tools") / "binance_connectivity_check.py"), "--output-dir", output_dir]
        if _is_yes(os.environ.get("BINANCE_TESTNET")):
            argv.append("--testnet")
        try:
            timeout_sec = float(os.environ.get("BINANCE_CONNECTIVITY_TIMEOUT_SEC", "8.0") or 8.0)
        except Exception:
            timeout_sec = 8.0
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout_sec)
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
    time_skew_failed = False
    pause_entries = _read_ops_pause(output_dir)
    if str(mode).upper() == "LIVE":
        try:
            for r in (connectivity.get("results", []) or []):
                if isinstance(r, dict) and str(r.get("probe", "") or "") == "exchange_info":
                    sample = r.get("sample", {}) if isinstance(r.get("sample", {}), dict) else {}
                    server_ms = int(sample.get("serverTime", 0) or 0)
                    break
        except Exception:
            server_ms = 0
        if server_ms > 0:
            skew_ms = int(server_ms) - int(now_ms)
            lim = int(rules.get("time_skew_max_ms", 1500) or 1500)
            if abs(int(skew_ms)) > int(lim):
                time_skew_failed = True
                action = str(rules.get("time_skew_action", "HALT") or "HALT").upper()
                if action == "HALT":
                    raise SystemExit(f"Time skew too large (HALT): skew_ms={skew_ms} limit_ms={lim}")
                if action == "ONLY_REDUCE":
                    _write_ops_pause(output_dir, True)
                    pause_entries = True

        ok_conn = bool(connectivity.get("ok", True))
        if not ok_conn:
            cat_actions = rules.get("connectivity_category_actions", {}) if isinstance(rules.get("connectivity_category_actions", {}), dict) else {}
            action = ""
            for cat in failed_categories:
                a = str(cat_actions.get(cat, "") or "").strip().upper()
                if a:
                    action = a
                    break
            if not action:
                action = str(rules.get("api_fetch_failed_action", "ONLY_REDUCE") or "ONLY_REDUCE").upper()
            if action == "HALT":
                raise SystemExit("Connectivity failed (HALT)")
            if action == "ONLY_REDUCE":
                _write_ops_pause(output_dir, True)
                pause_entries = True
    risk_mode = "ONLY_REDUCE" if pause_entries else "NORMAL"
    plan_path = _find_execution_plan_path(output_dir)
    plan = _load_execution_plan(plan_path) if plan_path else None
    prev_oms = _read_json(Path(output_dir) / "oms_state.json") or {}
    health = {
        "ts_ms": now_ms,
        "mode": mode,
        "output_dir": output_dir,
        "pause_entries": pause_entries,
        "policy_hash": policy_hash,
        "connectivity": dict(connectivity, failed_categories=failed_categories),
        "time": {"exchange_skew_ms": (int(server_ms) - int(now_ms)) if str(mode).upper() == "LIVE" and server_ms > 0 else None},
        "api": {"open_orders_error": "", "positions_error": ""},
    }
    (out_root / "healthcheck.json").write_text(json.dumps(health, ensure_ascii=False, indent=2), encoding="utf-8")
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

    recon = {
        "ts_ms": now_ms,
        "mode": mode,
        "output_dir": output_dir,
        "severity": "OK",
        "counts": {"open_orders": 0, "positions": 0},
        "diffs": [],
    }
    _append_jsonl(out_root / "reconciliation_report.jsonl", recon)

    conn_failed = str(mode).upper() == "LIVE" and (not bool(connectivity.get("ok", True)))
    if time_skew_failed and pause_entries:
        risk_reason = "time_skew"
    elif conn_failed and pause_entries:
        risk_reason = "connectivity_failed"
    else:
        risk_reason = "ops_pause" if pause_entries else "ok"
    risk = {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "new_mode": risk_mode, "reason": risk_reason}
    last_risk = _jsonl_last_obj(out_root / "risk_events.jsonl")
    last_mode = str((last_risk or {}).get("new_mode", "")).upper() if isinstance(last_risk, dict) else ""
    if str(risk_mode).upper() != last_mode:
        _append_jsonl(out_root / "risk_events.jsonl", risk)
        _append_jsonl(
            out_root / "executor_events.jsonl",
            {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "kind": "RISK_MODE_CHANGED", "new_mode": risk_mode, "reason": risk_reason},
        )

    snap = {
        "ts_ms": now_ms,
        "mode": mode,
        "output_dir": output_dir,
        "account": {"positions_count": 0, "total_notional": 0.0, "total_unrealized_pnl": 0.0},
        "income_24h": {"net_income": 0.0, "funding": 0.0, "fees": 0.0},
        "income_since_start": {"net_income": 0.0},
        "today_income": {"net_income": 0.0},
    }
    _append_jsonl(out_root / "live_pnl_snapshot.jsonl", snap)
    _append_jsonl(
        out_root / "executor_events.jsonl",
        {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "kind": "SNAPSHOT_WRITTEN"},
    )
    _append_jsonl(
        out_root / "executor_events.jsonl",
        {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "kind": "RECON_WRITTEN", "severity": str(recon.get("severity", "")).upper()},
    )

    date = time.strftime("%Y-%m-%d", time.gmtime(now_ms / 1000))
    daily_path = out_root / "live_pnl_daily.csv"
    if daily_path.exists():
        try:
            text = daily_path.read_text(encoding="utf-8").splitlines()
        except Exception:
            text = []
        if not text:
            text = ["date,net_income"]
        if all((not ln.startswith(date + ",")) for ln in text[1:]):
            text.append(f"{date},0.0")
        daily_path.write_text("\n".join(text) + "\n", encoding="utf-8")
    else:
        daily_path.write_text("date,net_income\n" + f"{date},0.0\n", encoding="utf-8")

    oms_state = {
        "ts_ms": now_ms,
        "mode": mode,
        "output_dir": output_dir,
        "pause_entries": pause_entries,
        "risk_mode": risk_mode,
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
            confirmed = _is_yes(os.environ.get("CONFIRM_EXECUTE_PLAN")) or _is_yes(os.environ.get("CONFIRM_LIVE"))
            argv = [sys.executable, str(Path("tools") / "execute_plan.py"), "--output-dir", output_dir]
            if _is_yes(os.environ.get("BINANCE_TESTNET")):
                argv.append("--testnet")
            if mode in {"DRY_RUN", "OFF"} or not confirmed:
                argv.append("--dry-run")
            p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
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
                raise SystemExit(int(p.returncode))

    try:
        p = subprocess.run(
            [sys.executable, str(Path("tools") / "m5_exec_quality_report.py"), "--output-dir", output_dir],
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

    _append_jsonl(
        out_root / "executor_events.jsonl",
        {"ts_ms": now_ms, "mode": mode, "output_dir": output_dir, "kind": "EXECUTOR_END", "status": "OK"},
    )

    print("EXECUTOR OK")


if __name__ == "__main__":
    main()
