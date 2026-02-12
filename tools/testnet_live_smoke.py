import os
import subprocess
import sys
from pathlib import Path
import json

try:
    from tools.runtime_env import get_repo_root

    root = get_repo_root()
except Exception:
    root = Path(__file__).resolve().parents[1]

try:
    from tools.binance_secrets import load_binance_key_secret
except Exception:
    from binance_secrets import load_binance_key_secret


def _is_yes(s: str | None) -> bool:
    try:
        from tools.runtime_env import is_yes

        return is_yes(s)
    except Exception:
        return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}

def _load_m9_cfg() -> dict:
    cfg_env = str(os.environ.get("M9_CFG", "") or "").strip()
    p = Path(cfg_env) if cfg_env else (root / "configs" / "m9_acceptance.json")
    if not p.exists():
        return {}
    try:
        obj = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def main():
    try:
        from tools.runtime_env import get_output_dir

        output_dir = get_output_dir()
    except Exception:
        output_dir = os.environ.get("OUTPUT_DIR", "reports")
    if not _is_yes(os.environ.get("BINANCE_TESTNET")):
        raise SystemExit("Refusing live smoke without BINANCE_TESTNET=1")

    mode = str(os.environ.get("EXECUTOR_MODE", "dry_run") or "").upper()
    if mode not in {"LIVE", "TESTNET_LIVE", "LIVE_TESTNET", "PROD", "PRODUCTION"}:
        raise SystemExit("Refusing live smoke without EXECUTOR_MODE=live")

    if not (_is_yes(os.environ.get("CONFIRM_EXECUTE_PLAN")) or _is_yes(os.environ.get("CONFIRM_LIVE"))):
        raise SystemExit("Refusing live smoke without CONFIRM_EXECUTE_PLAN=1 (or CONFIRM_LIVE=1)")

    load_binance_key_secret()

    os.environ["APPLY_EXECUTION_PLAN"] = "1"
    os.environ["APPLY_PLAN_MIN_INTERVAL_SEC"] = "0"

    argv_probe = [
        sys.executable,
        "-m",
        "tools.binance_connectivity_check",
        "--output-dir",
        str(output_dir).replace("\\", "/"),
        "--testnet",
    ]
    p0 = subprocess.run(argv_probe, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if p0.returncode != 0:
        print((p0.stdout or "").strip())
        raise SystemExit(int(p0.returncode))

    import run_executor

    run_executor.main()

    cfg = _load_m9_cfg()
    require_ach = _is_yes(os.environ.get("REQUIRE_ACHIEVEMENT", str(cfg.get("require_achievement", True))))
    max_ach_bps = str(os.environ.get("MAX_ACHIEVEMENT_BPS", str(cfg.get("max_achievement_bps", 300))) or "300").strip()
    max_age_sec = str(cfg.get("max_age_sec", 900) or 900).strip()

    argv = [
        sys.executable,
        "-m",
        "tools.m9_execution_check",
        "--output-dir",
        str(output_dir).replace("\\", "/"),
        "--require-apply",
        "--require-no-order-errors",
        "--require-stops",
        "--max-age-sec",
        max_age_sec,
    ]
    if require_ach:
        argv += ["--require-achievement", "--max-achievement-bps", max_ach_bps]
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print((p.stdout or "").strip())
    raise SystemExit(int(p.returncode))


if __name__ == "__main__":
    main()
