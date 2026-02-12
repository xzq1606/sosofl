import argparse
import json
import os
import shutil
import time
from pathlib import Path


def _is_yes(x: str | None) -> bool:
    return str(x or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(_read_text(path))
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def _safe_int(x, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return default


def _file_fresh(path: Path, max_age_sec: int, now: float) -> tuple[bool, dict]:
    if not path.exists():
        return False, {"exists": False}
    try:
        st = path.stat()
    except Exception:
        return False, {"exists": True, "stat_ok": False}
    age_sec = int(max(0, now - float(st.st_mtime)))
    return age_sec <= int(max_age_sec), {"exists": True, "stat_ok": True, "age_sec": age_sec, "mtime": int(st.st_mtime)}

def _resolve_config_path(p: str) -> tuple[Path, dict]:
    raw = str(p or "").strip()
    if not raw:
        return Path(raw), {"raw": raw, "resolved": raw, "found": False}
    candidates = [Path(raw)]
    if not candidates[0].is_absolute():
        candidates.append(Path("/opt/quant-sosofl") / raw)
        candidates.append(Path.cwd() / raw)
    for c in candidates:
        try:
            if c.exists():
                return c, {"raw": raw, "resolved": c.as_posix(), "found": True, "candidates": [x.as_posix() for x in candidates]}
        except Exception:
            continue
    return candidates[0], {"raw": raw, "resolved": candidates[0].as_posix(), "found": False, "candidates": [x.as_posix() for x in candidates]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--pipeline-config", default="")
    ap.add_argument("--max-age-sec", default="600")
    args = ap.parse_args()

    now = time.time()
    output_dir = str(args.output_dir or os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    lock_dir = str(os.environ.get("LOCK_DIR", output_dir) or output_dir).strip() or output_dir
    env_pipeline_cfg = str(os.environ.get("PIPELINE_CONFIG", "") or "").strip()
    pipeline_cfg = str(args.pipeline_config or "").strip() or "configs/daily_pipeline_mainnet_rollout_0_dryrun.json"
    max_age_sec = _safe_int(args.max_age_sec, 600)

    out = Path(output_dir)
    cfg_path, cfg_meta = _resolve_config_path(pipeline_cfg)

    env = {
        "EXECUTOR_MODE": str(os.environ.get("EXECUTOR_MODE", "") or "").strip(),
        "ALLOW_MAINNET_LIVE": str(os.environ.get("ALLOW_MAINNET_LIVE", "") or "").strip(),
        "APPLY_EXECUTION_PLAN": str(os.environ.get("APPLY_EXECUTION_PLAN", "") or "").strip(),
        "CONFIRM_EXECUTE_PLAN": str(os.environ.get("CONFIRM_EXECUTE_PLAN", "") or "").strip(),
        "BINANCE_TESTNET": str(os.environ.get("BINANCE_TESTNET", "") or "").strip(),
        "OUTPUT_DIR": output_dir.replace("\\", "/"),
        "LOCK_DIR": lock_dir.replace("\\", "/"),
    }

    reasons = []
    warnings = []
    details = {"env": env, "paths": {}, "artifacts": {}, "pipeline_config": {"path": cfg_path.as_posix(), "resolve": cfg_meta}}

    if env_pipeline_cfg:
        env_cfg_path, env_cfg_meta = _resolve_config_path(env_pipeline_cfg)
        details["pipeline_config"]["env_resolve"] = env_cfg_meta
        if env_cfg_path.as_posix() != cfg_path.as_posix():
            reasons.append(f"PIPELINE_CONFIG mismatch (env={env_pipeline_cfg} arg={pipeline_cfg})")

    if env["EXECUTOR_MODE"].lower() != "dry_run":
        reasons.append(f"EXECUTOR_MODE must be dry_run (got {env['EXECUTOR_MODE'] or 'EMPTY'})")
    if _is_yes(env["ALLOW_MAINNET_LIVE"]):
        reasons.append("ALLOW_MAINNET_LIVE must be 0 (refuse any mainnet trading)")
    if _is_yes(env["APPLY_EXECUTION_PLAN"]) or _is_yes(env["CONFIRM_EXECUTE_PLAN"]):
        reasons.append("APPLY_EXECUTION_PLAN/CONFIRM_EXECUTE_PLAN must be 0 in Step A")
    if env["OUTPUT_DIR"] != env["LOCK_DIR"]:
        reasons.append(f"OUTPUT_DIR must equal LOCK_DIR (OUTPUT_DIR={env['OUTPUT_DIR']} LOCK_DIR={env['LOCK_DIR']})")

    try:
        total, used, free = shutil.disk_usage(str(out))
        details["paths"]["disk_free_gb"] = round(float(free) / (1024**3), 2)
    except Exception:
        details["paths"]["disk_free_gb"] = None

    if not out.exists():
        reasons.append(f"OUTPUT_DIR not found: {out.as_posix()}")

    if not cfg_path.exists():
        reasons.append(f"pipeline config not found: {cfg_path.as_posix()}")
        cfg = {}
    else:
        cfg = _load_json(cfg_path)
        if not cfg:
            reasons.append(f"pipeline config invalid json: {cfg_path.as_posix()}")
        details["pipeline_config"]["loaded"] = bool(cfg)
        if isinstance(cfg.get("executor", {}), dict):
            mx = cfg.get("executor", {}).get("max_total_notional", None)
            try:
                mxn = float(mx) if mx is not None else None
            except Exception:
                mxn = None
            details["pipeline_config"]["executor_max_total_notional"] = mxn
            if mxn is not None and mxn != 0.0:
                warnings.append(f"pipeline executor.max_total_notional expected 0 for dryrun (got {mxn})")
        if isinstance(cfg.get("executor", {}), dict):
            testnet = cfg.get("executor", {}).get("testnet", None)
            if testnet is True:
                warnings.append("pipeline executor.testnet=true (Step A intended mainnet dry_run)")

    required_artifacts = ["healthcheck.json", "live_pnl_snapshot.jsonl", "executor_events.jsonl", "reconciliation_report.jsonl"]
    optional_artifacts = ["risk_events.jsonl"]
    artifacts = required_artifacts + optional_artifacts
    for name in artifacts:
        ok, meta = _file_fresh(out / name, max_age_sec=max_age_sec, now=now)
        details["artifacts"][name] = meta
        if not ok and name in required_artifacts:
            reasons.append(f"artifact stale/missing: {name}")
        if not ok and name in optional_artifacts:
            warnings.append(f"artifact stale/missing (optional): {name}")

    overall = "GO" if not reasons else "NO-GO"
    payload = {
        "ts_ms": int(now * 1000),
        "overall": overall,
        "reasons": reasons,
        "warnings": warnings,
        "details": details,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    if overall != "GO":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
