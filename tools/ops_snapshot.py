import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _parse_env_file(text: str) -> dict:
    out: dict[str, str] = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _run(cmd: list[str], timeout_sec: int = 10) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout_sec, text=True)
        return int(p.returncode), str(p.stdout or "")
    except Exception as e:
        return 2, f"{type(e).__name__}: {e}"


def _load_build_info(repo_dir: Path, output_dir: Path | None) -> dict | None:
    try:
        cands = []
        if output_dir:
            cands.append(output_dir / "build_info.json")
        cands.append(repo_dir / "build_info.json")
        for p in cands:
            if not p.exists():
                continue
            obj = json.loads(_read_text(p) or "{}")
            if isinstance(obj, dict):
                return obj
        return None
    except Exception:
        return None


def _compute_repo_content_hash(repo_dir: Path) -> dict | None:
    try:
        from tools.repo_fingerprint import compute_content_hash

        h, n = compute_content_hash(repo_dir)
        return {"content_hash": h, "files": n}
    except Exception:
        return None


def _read_lock_payload(lock_path: Path) -> dict | None:
    try:
        raw = _read_text(lock_path).strip()
        if not raw:
            return None
        try:
            obj = json.loads(raw.splitlines()[0])
            return obj if isinstance(obj, dict) else {"raw": raw}
        except Exception:
            return {"raw": raw}
    except Exception:
        return None


def _collect_locks(lock_dir: Path) -> dict:
    names = [
        "supervisor.systemd.lock",
        "supervisor.lock",
        "executor_loop.lock",
        "executor_loop.systemd.lock",
        "fast_gate.lock",
        "fast_gate.systemd.lock",
        "daily_status.systemd.lock",
        "daily_gate.systemd.lock",
        "production_gate.systemd.lock",
        "production_gate_evidence.systemd.lock",
        "auto_upgrade.systemd.lock",
        "auto_rollback.systemd.lock",
        "auto_remediate.systemd.lock",
        "status_snapshot.systemd.lock",
        "error_budget.systemd.lock",
        "capital_readiness.systemd.lock",
        "official_alignment.systemd.lock",
        "daily_attribution.systemd.lock",
        "cost_deviation_report.systemd.lock",
        "weekly_profit_review.systemd.lock",
        "multi_symbol_evidence.systemd.lock",
        "plan_publish.systemd.lock",
        "overlay_calibration.systemd.lock",
        "profitability_soft_gate.systemd.lock",
        "alert_notifier.systemd.lock",
        "binance_change_watch.systemd.lock",
        "testnet_smoke.systemd.lock",
    ]
    out: dict[str, dict] = {}
    for name in names:
        p = lock_dir / name
        item = {"path": p.as_posix(), "exists": p.exists(), "payload": _read_lock_payload(p)}
        out[name] = item
    try:
        if lock_dir.exists():
            for p in sorted(lock_dir.glob("*.lock"), key=lambda x: x.name):
                name = p.name
                if name in out:
                    continue
                out[name] = {"path": p.as_posix(), "exists": True, "payload": _read_lock_payload(p)}
    except Exception:
        pass
    return out


def _tail_jsonl(path: Path, n: int = 200) -> list[dict]:
    try:
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()[-n:]
        out: list[dict] = []
        for line in lines:
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    out.append(obj)
            except Exception:
                continue
        return out
    except Exception:
        return []


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--env-file", default="")
    p.add_argument("--repo-dir", default=".")
    p.add_argument("--pretty", action="store_true")
    p.add_argument("--run-qa-check", action="store_true")
    p.add_argument("--run-production-gate", action="store_true")
    args = p.parse_args(argv)

    ts_ms = int(time.time() * 1000)
    repo_dir = Path(args.repo_dir).resolve()

    env_from_file: dict[str, str] = {}
    env_candidates = []
    if args.env_file:
        env_candidates.append(Path(args.env_file))
    else:
        env_candidates.extend(
            [
                Path("/etc/quant-sosofl/env.phase_e"),
                Path("/etc/quant-sosofl/env.mainnet"),
                Path("/etc/quant-sosofl/env"),
            ]
        )
    env_file = None
    for cand in env_candidates:
        if cand.exists():
            env_file = cand
            break
    if env_file is not None:
        env_from_file = _parse_env_file(_read_text(env_file))

    env_effective = dict(os.environ)
    env_effective.update({k: v for k, v in env_from_file.items() if v is not None})

    output_dir = str(env_effective.get("OUTPUT_DIR", "") or "").strip()
    lock_dir = str(env_effective.get("LOCK_DIR", "") or "").strip() or output_dir or ".locks"
    out_path = Path(output_dir) if output_dir else None
    lock_path = Path(lock_dir)

    drills = {
        k: env_effective.get(k)
        for k in [
            "BINANCE_CONNECTIVITY_FORCE_FAIL",
            "BINANCE_FORCE_OPEN_ORDERS_FAIL",
            "BINANCE_FORCE_POSITIONS_FAIL",
            "BINANCE_CONNECTIVITY_FORCE_SERVER_TIME_SKEW_MS",
            "GATE_IGNORE_OPS_PAUSE",
        ]
        if str(env_effective.get(k, "") or "").strip() != ""
    }

    systemd = {}
    if os.name != "nt":
        rc, out = _run(["systemctl", "status", "--no-pager", "quant-sosofl-phasee-executor-loop.service"], timeout_sec=8)
        systemd["phasee_executor_loop_status_rc"] = rc
        systemd["phasee_executor_loop_status"] = out.strip().splitlines()[:40]
        rc, out = _run(["systemctl", "status", "--no-pager", "quant-sosofl-supervisor.service"], timeout_sec=8)
        systemd["supervisor_status_rc"] = rc
        systemd["supervisor_status"] = out.strip().splitlines()[:40]
        rc, out = _run(["systemctl", "list-timers", "--all"], timeout_sec=8)
        systemd["timers_rc"] = rc
        systemd["timers"] = [x for x in out.splitlines() if "quant-sosofl" in x]
    else:
        systemd["error"] = "windows"

    alerts = {}
    alerts_path = out_path / "alerts.jsonl" if out_path else None
    recent_alerts = _tail_jsonl(alerts_path, n=200) if alerts_path else []
    alerts["alerts_path"] = alerts_path.as_posix() if alerts_path else None
    alerts["alerts_recent"] = len(recent_alerts)
    if recent_alerts:
        alerts["alerts_tail"] = recent_alerts[-30:]

    gates = {"qa_check": {"ran": False}, "production_gate": {"ran": False}}
    if args.run_qa_check:
        rc, out = _run([sys.executable, str((repo_dir / "tools" / "qa_check.py").resolve())], timeout_sec=300)
        gates["qa_check"] = {"ran": True, "rc": rc, "ok": rc == 0, "output_tail": out.splitlines()[-80:]}
    if args.run_production_gate:
        py = repo_dir / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        cmd = [str(py), "-m", "tools.production_gate"] if py.exists() else [sys.executable, "-m", "tools.production_gate"]
        rc, out = _run(cmd, timeout_sec=600)
        gates["production_gate"] = {"ran": True, "rc": rc, "ok": rc == 0, "output_tail": out.splitlines()[-120:]}

    build_info = _load_build_info(repo_dir, out_path)
    current_hash = _compute_repo_content_hash(repo_dir)
    expected_hash = str((build_info or {}).get("content_hash", "") or "") if isinstance(build_info, dict) else ""
    drift = None
    if current_hash and expected_hash:
        drift = {"expected_content_hash": expected_hash, "current_content_hash": current_hash.get("content_hash"), "match": expected_hash == current_hash.get("content_hash")}

    sizes = {}
    if out_path:
        for name in [
            "executor_events.jsonl",
            "risk_events.jsonl",
            "reconciliation_report.jsonl",
            "alerts.jsonl",
            "live_pnl_snapshot.jsonl",
            "live_pnl_daily.csv",
            "mcp_audit.jsonl",
        ]:
            pth = out_path / name
            if not pth.exists():
                continue
            try:
                sizes[name] = int(pth.stat().st_size)
            except Exception:
                continue

    obj = {
        "ts_ms": ts_ms,
        "repo_dir": repo_dir.as_posix(),
        "env_file": env_file.as_posix() if env_file is not None else None,
        "env_file_candidates": [p.as_posix() for p in env_candidates],
        "env": {
            k: env_effective.get(k)
            for k in [
                "OUTPUT_DIR",
                "OUTPUT_DIR_STRICT",
                "LOCK_DIR",
                "ACCEPTANCE_PROFILE",
                "EXECUTOR_MODE",
                "BINANCE_TESTNET",
                "APPLY_EXECUTION_PLAN",
                "CONFIRM_EXECUTE_PLAN",
                "RISK_POLICY_PATH",
                "PIPELINE_CONFIG",
                "BINANCE_SECRETS_FILE",
            ]
            if k in env_effective
        },
        "drills": drills,
        "locks": _collect_locks(lock_path),
        "systemd": systemd,
        "alerts": alerts,
        "gates": gates,
        "build_info": build_info,
        "deploy_consistency": drift,
        "sizes_bytes": sizes,
    }
    print(json.dumps(obj, ensure_ascii=False, indent=2 if args.pretty else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
