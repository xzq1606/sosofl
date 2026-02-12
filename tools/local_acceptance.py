import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from tools.net_probe import probe_http_get, to_dict as probe_to_dict


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _write_json(path: Path, obj) -> None:
    _write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def _run(argv: list[str], env: dict, timeout_sec: int = 600) -> dict:
    t0 = time.time()
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, timeout=timeout_sec)
    out = str(p.stdout or "")
    return {
        "argv": argv,
        "rc": int(p.returncode),
        "ok": int(p.returncode) == 0,
        "elapsed_ms": int((time.time() - t0) * 1000),
        "output_tail": out.splitlines()[-200:],
    }


def _rank_files_by_size(root: Path, glob_pat: str = "**/*") -> list[dict]:
    out = []
    for p in root.glob(glob_pat):
        if not p.is_file():
            continue
        try:
            sz = int(p.stat().st_size)
        except Exception:
            continue
        out.append({"path": p.as_posix(), "size_bytes": sz})
    out.sort(key=lambda x: (-x["size_bytes"], x["path"]))
    return out[:50]


def _make_run_dir(out_root: Path) -> tuple[str, Path]:
    run_id = time.strftime("%Y%m%d_%H%M%S", time.gmtime()) + f"_{os.getpid()}"
    run_dir = out_root / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_id, run_dir


def _make_fixture(out_root: Path) -> dict:
    now_ms = _utc_ms()
    run_id, run_dir = _make_run_dir(out_root)
    output_dir = run_dir.as_posix()

    _write_json(run_dir / "manifest.json", {"run_id": run_id, "ts_ms": now_ms, "output_dir": output_dir})

    _write_json(
        out_root / "healthcheck.json",
        {
            "ts_ms": now_ms,
            "mode": "NORMAL",
            "output_dir": output_dir,
            "pause_entries": False,
            "policy_hash": "local",
            "connectivity": {"ok": True, "results": []},
            "api": {"open_orders_error": "", "positions_error": ""},
            "time": {"exchange_skew_ms": 0},
        },
    )

    snaps = []
    for dt_min in range(20, -1, -2):
        ts_ms = now_ms - int(dt_min * 60 * 1000)
        snaps.append(
            {
                "ts_ms": ts_ms,
                "mode": "NORMAL",
                "output_dir": output_dir,
                "account": {"positions_count": 0, "total_notional": 0.0, "total_unrealized_pnl": 0.0},
                "income_24h": {"net_income": 0.0, "funding": 0.0, "fees": 0.0},
                "income_since_start": {"net_income": 0.0},
                "today_income": {"net_income": 0.0},
            }
        )
    _write_text(out_root / "live_pnl_snapshot.jsonl", "".join([json.dumps(s, ensure_ascii=False) + "\n" for s in snaps]))

    _write_text(out_root / "live_pnl_daily.csv", "date,net_income\n" + time.strftime("%Y-%m-%d", time.gmtime(now_ms / 1000)) + ",0.0\n")

    _write_text(
        out_root / "reconciliation_report.jsonl",
        json.dumps(
            {"ts_ms": now_ms, "mode": "NORMAL", "output_dir": output_dir, "severity": "OK", "counts": {"open_orders": 0, "positions": 0}, "diffs": []},
            ensure_ascii=False,
        )
        + "\n",
    )

    _write_text(
        out_root / "risk_events.jsonl",
        json.dumps({"ts_ms": now_ms, "mode": "NORMAL", "output_dir": output_dir, "new_mode": "NORMAL", "reason": "ok"}, ensure_ascii=False) + "\n",
    )

    _write_text(out_root / "alerts.jsonl", "")

    _write_json(out_root / "m5_drill_results.json", [{"name": "local_fixture", "status": "PASS", "ts_ms": now_ms, "elapsed_ms": 1}])

    _write_json(
        out_root / "m5_exec_quality_report.json",
        {
            "ts_ms": now_ms,
            "output_dir": out_root.as_posix(),
            "plan_hash": "local",
            "counts": {"orders": 0, "fills": 0, "cancels": 0},
            "rates": {"fill_rate": 0.0, "cancel_rate": 0.0},
            "adverse_slippage_bps": {"count": 0, "mean": 0.0, "p50": 0.0, "p90": 0.0, "max": 0.0},
            "source": {"plan_result": ""},
        },
    )

    rank_cols = "Symbol,ReturnPct,Max Drawdown,PnL_to_DD,Trade Count\n"
    rows = []
    for i in range(1, 31):
        rows.append(f"SYM{i}USDT,{0.1*i:.3f},{-0.01*i:.3f},{10+i},{i}\n")
    _write_text(run_dir / "universe_rank_dynamic_90d.csv", rank_cols + "".join(rows))
    _write_text(run_dir / "universe_rank_dynamic_30d.csv", rank_cols + "".join(rows))
    _write_text(run_dir / "universe_whitelist_dynamic_90d.csv", "Symbol\n" + "".join([f"SYM{i}USDT\n" for i in range(1, 11)]))
    _write_text(run_dir / "universe_whitelist_dynamic_30d.csv", "Symbol\n" + "".join([f"SYM{i}USDT\n" for i in range(1, 11)]))

    return {"ts_ms": now_ms, "run_id": run_id, "output_dir": output_dir}


def _net_ok(probe_obj: dict) -> bool:
    try:
        sr = float(probe_obj.get("success_rate", 0.0) or 0.0)
        p95 = probe_obj.get("latency_ms", {}).get("p95", None) if isinstance(probe_obj.get("latency_ms", {}), dict) else None
        p95_f = float(p95) if p95 is not None else 1e18
        max_fail_sec = float(probe_obj.get("max_consecutive_failure_sec", 0.0) or 0.0)
    except Exception:
        return False
    return sr >= 0.98 and p95_f <= 1200.0 and max_fail_sec <= 10.0


def _has_binance_secrets(env: dict) -> bool:
    if str(env.get("BINANCE_API_KEY", "") or env.get("BINANCE_KEY", "")).strip() and str(env.get("BINANCE_API_SECRET", "") or env.get("BINANCE_SECRET", "")).strip():
        return True
    file_env = str(env.get("BINANCE_SECRETS_FILE", "") or "").strip()
    if not file_env:
        return False
    p = Path(file_env)
    if not p.exists():
        return False
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return False
    if not isinstance(obj, dict):
        return False
    k = str(obj.get("BINANCE_API_KEY") or obj.get("api_key") or obj.get("key") or "").strip()
    s = str(obj.get("BINANCE_API_SECRET") or obj.get("api_secret") or obj.get("secret") or "").strip()
    return bool(k and s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="auto", choices=["auto", "offline", "online"])
    ap.add_argument("--profile", default="smoke")
    ap.add_argument("--probe-url", default="https://api.binance.com/api/v3/time")
    ap.add_argument("--probe-attempts", type=int, default=60)
    ap.add_argument("--probe-interval-sec", type=float, default=1.0)
    ap.add_argument("--probe-timeout-sec", type=float, default=5.0)
    ap.add_argument("--no-env-proxy", action="store_true")
    ap.add_argument("--out-root", default="")
    args = ap.parse_args()

    out_root = Path(str(args.out_root).strip()) if str(args.out_root).strip() else (Path(os.environ.get("TEMP", ".")) / f"qs_local_acceptance_{int(time.time())}")
    out_root.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["OUTPUT_DIR"] = out_root.as_posix()
    env["LOCK_DIR"] = out_root.as_posix()
    env["OUTPUT_DIR_STRICT"] = "1"
    env.setdefault("EXECUTOR_MODE", "dry_run")
    env.setdefault("BINANCE_TESTNET", "1")
    env.setdefault("ACCEPTANCE_PROFILE", str(args.profile))

    report: dict = {"ts_ms": _utc_ms(), "out_root": out_root.as_posix(), "mode": str(args.mode), "steps": []}

    probe_res = probe_http_get(
        url=str(args.probe_url),
        attempts=int(args.probe_attempts),
        interval_sec=float(args.probe_interval_sec),
        timeout_sec=float(args.probe_timeout_sec),
        use_env_proxy=not bool(args.no_env_proxy),
    )
    probe_obj = probe_to_dict(probe_res)
    report["net_probe"] = probe_obj
    report["net_thresholds"] = {"success_rate_min": 0.98, "p95_ms_max": 1200.0, "max_consecutive_failure_sec_max": 10.0}

    chosen = str(args.mode)
    if chosen == "auto":
        net_ok = _net_ok(probe_obj)
        secrets_ok = _has_binance_secrets(env)
        chosen = "online" if (net_ok and secrets_ok) else "offline"
        report["chosen_reason"] = {"net_ok": net_ok, "secrets_ok": secrets_ok}
    report["chosen"] = chosen

    fixture = _make_fixture(out_root)
    report["fixture"] = fixture

    steps = report["steps"]
    steps.append({"name": "qa_check", "result": _run([sys.executable, "-m", "tools.qa_check"], env=env, timeout_sec=600)})
    steps.append({"name": "m5_strategy_report", "result": _run([sys.executable, "-m", "tools.m5_strategy_report"], env=env, timeout_sec=600)})

    if chosen == "online":
        steps.append({"name": "production_gate_smoke", "result": _run([sys.executable, "-m", "tools.production_gate", "--profile", str(args.profile)], env=env, timeout_sec=900)})
    else:
        steps.append({"name": "milestone_check", "result": _run([sys.executable, "-m", "tools.milestone_check"], env=env, timeout_sec=600)})

    report["sizes_top"] = _rank_files_by_size(out_root, glob_pat="**/*")
    _write_json(out_root / "local_acceptance_report.json", report)
    print(out_root.as_posix())
    print("WROTE", (out_root / "local_acceptance_report.json").as_posix())

    ok = True
    for s in steps:
        r = s.get("result", {}) if isinstance(s.get("result", {}), dict) else {}
        if not bool(r.get("ok", False)):
            ok = False
    if not ok:
        raise SystemExit("LOCAL_ACCEPTANCE NO-GO")


if __name__ == "__main__":
    main()
