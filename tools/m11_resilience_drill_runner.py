import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _run_once(label: str, env: dict) -> dict:
    t0 = time.time()
    p = subprocess.run(
        [sys.executable, "run_executor.py"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    dt_ms = int((time.time() - t0) * 1000)
    out = (p.stdout or "").strip()
    return {"label": label, "returncode": int(p.returncode), "ms": dt_ms, "out_tail": out[-1200:]}


def _extract_server_local_ms(payload: dict) -> tuple[int, int | None]:
    try:
        results = list(payload.get("results", []) or [])
    except Exception:
        results = []
    for want in ["time", "exchange_info"]:
        for r in results:
            if not (isinstance(r, dict) and str(r.get("probe", "") or "") == want):
                continue
            sample = r.get("sample", {}) if isinstance(r.get("sample", {}), dict) else {}
            try:
                server_ms = int(sample.get("serverTime", 0) or 0)
            except Exception:
                server_ms = 0
            try:
                local_ms = int(sample.get("localTime", 0) or 0)
            except Exception:
                local_ms = 0
            return int(server_ms), (int(local_ms) if local_ms > 0 else None)
    return 0, None


def _neutralize_time_skew_env(base_env: dict) -> dict:
    env = dict(base_env)
    env.pop("BINANCE_CONNECTIVITY_FORCE_FAIL", None)
    env.pop("BINANCE_CONNECTIVITY_FORCE_SERVER_TIME_SKEW_MS", None)
    p = subprocess.run(
        [sys.executable, "tools/binance_connectivity_check.py", "--output-dir", env.get("OUTPUT_DIR", "reports"), "--testnet"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    try:
        payload = json.loads(p.stdout) if p.stdout else {}
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    server_ms, local_ms = _extract_server_local_ms(payload)
    if server_ms <= 0:
        return dict(base_env)
    now_ms = int(time.time() * 1000)
    skew_base_ms = int(local_ms) if isinstance(local_ms, int) and local_ms > 0 else int(now_ms)
    skew_ms = int(server_ms) - int(skew_base_ms)
    env2 = dict(base_env)
    env2["BINANCE_CONNECTIVITY_FORCE_SERVER_TIME_SKEW_MS"] = str(int(-skew_ms))
    return env2


def _append_alert(output_dir: Path, kind: str, status: str, note: str | None = None, **extra):
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        payload = {"ts_ms": int(time.time() * 1000), "kind": kind, "status": status, "note": note}
        payload.update(extra)
        with (output_dir / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--testnet", action="store_true")
    ap.add_argument("--expect-time-skew-halt", action="store_true")
    args = ap.parse_args()

    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    report_path = out_root / "m11_resilience_drill_report.json"
    drill_results = []
    try:
        base_env = dict(os.environ)
        base_env["OUTPUT_DIR"] = str(out_root).replace("\\", "/")
        base_env["BINANCE_TESTNET"] = "1" if args.testnet or _is_yes(base_env.get("BINANCE_TESTNET")) else "0"
        base_env["EXECUTOR_MODE"] = "LIVE"
        base_env.pop("APPLY_EXECUTION_PLAN", None)
        base_env.pop("CONFIRM_EXECUTE_PLAN", None)
        base_env.pop("CONFIRM_LIVE", None)

        env_ok = _neutralize_time_skew_env(base_env)
        drill_results.append(_run_once("restart_baseline_live_1", env_ok))
        drill_results.append(_run_once("baseline_live", env_ok))
        health_ok = _load_json(out_root / "healthcheck.json") or {}
        if str(health_ok.get("mode", "") or "").upper() != "LIVE":
            raise SystemExit(f"M11 NO-GO: baseline should write healthcheck with mode=LIVE rc={drill_results[-1]['returncode']}")

        env_fail = _neutralize_time_skew_env(base_env)
        env_fail["BINANCE_CONNECTIVITY_FORCE_FAIL"] = "1"
        drill_results.append(_run_once("connectivity_forced_fail", env_fail))
        health_fail = _load_json(out_root / "healthcheck.json") or {}
        paused = bool(health_fail.get("pause_entries", False))
        if not paused:
            raise SystemExit("M11 NO-GO: connectivity fail should set pause_entries=True (ONLY_REDUCE)")

        env_skew = dict(env_ok)
        env_skew.pop("BINANCE_CONNECTIVITY_FORCE_FAIL", None)
        env_skew["BINANCE_CONNECTIVITY_FORCE_SERVER_TIME_SKEW_MS"] = "60000"
        drill_results.append(_run_once("time_skew_forced", env_skew))
        if args.expect_time_skew_halt:
            if drill_results[-1]["returncode"] == 0:
                raise SystemExit("M11 NO-GO: time skew drill expected HALT (non-zero exit)")

        dup = {}
        try:
            p = out_root / "executor_events.jsonl"
            if p.exists():
                for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if not ln.strip():
                        continue
                    try:
                        obj = json.loads(ln)
                    except Exception:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    cid = str(obj.get("clientOrderId", "") or "").strip()
                    oid = obj.get("orderId", None)
                    if isinstance(obj.get("result", None), dict) and (oid is None):
                        oid = obj["result"].get("orderId", None)
                    if cid and oid is not None:
                        dup.setdefault(cid, set()).add(str(oid))
        except Exception:
            dup = {}
        bad = [cid for cid, s in dup.items() if len(s) > 1]
        if bad:
            raise SystemExit(f"M11 NO-GO: duplicate clientOrderId maps to multiple orderIds: {bad[:5]}")

        report = {
            "ts_ms": int(time.time() * 1000),
            "output_dir": str(out_root).replace("\\", "/"),
            "status": "PASS",
            "results": drill_results,
        }
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        _append_alert(Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports")), "m11_resilience_drill", "PASS", "ok", drill_output_dir=str(out_root).replace("\\", "/"))
        print("M11_RESILIENCE PASS")
    except SystemExit as e:
        report = {
            "ts_ms": int(time.time() * 1000),
            "output_dir": str(out_root).replace("\\", "/"),
            "status": "FAIL",
            "error": str(e),
            "results": drill_results,
        }
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        _append_alert(Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports")), "m11_resilience_drill", "FAIL", str(e), drill_output_dir=str(out_root).replace("\\", "/"))
        raise
    except Exception as e:
        report = {
            "ts_ms": int(time.time() * 1000),
            "output_dir": str(out_root).replace("\\", "/"),
            "status": "ERROR",
            "error": str(e),
            "results": drill_results,
        }
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        _append_alert(Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports")), "m11_resilience_drill", "ERROR", str(e), drill_output_dir=str(out_root).replace("\\", "/"))
        raise


if __name__ == "__main__":
    main()
