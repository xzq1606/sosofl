import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _run(argv: list[str], env: dict | None = None, timeout_sec: float = 60.0) -> tuple[int, str]:
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env, timeout=timeout_sec)
    return int(p.returncode), (p.stdout or "")


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _load_latest_health(output_dir: str) -> dict:
    p = Path(output_dir) / "healthcheck.json"
    return _load_json(p) or {}

def _blocking_reason(health: dict) -> str | None:
    if not isinstance(health, dict):
        return None
    api = health.get("api", {}) if isinstance(health.get("api", {}), dict) else {}
    probe = api.get("probe", None)
    if isinstance(probe, dict):
        err = str(probe.get("error", "") or "").strip()
        if "Missing BINANCE_API_KEY" in err or "BINANCE_SECRETS_FILE" in err:
            return err
    err2 = str(api.get("failure_summary", "") or "").strip()
    if "Missing BINANCE_API_KEY" in err2 or "BINANCE_SECRETS_FILE" in err2:
        return err2
    return None


def _write_results(results: list[dict]):
    out = _output_root()
    out.mkdir(parents=True, exist_ok=True)
    p = out / "m5_drill_results.json"
    p.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {p.as_posix()}")


def _case(name: str, fn) -> dict:
    t0 = time.time()
    try:
        detail = fn()
        return {"name": name, "status": "PASS", "ts_ms": _utc_ms(), "elapsed_ms": int((time.time() - t0) * 1000), "detail": detail}
    except KeyboardInterrupt:
        raise
    except BaseException as e:
        return {"name": name, "status": "FAIL", "ts_ms": _utc_ms(), "elapsed_ms": int((time.time() - t0) * 1000), "error": str(e)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--testnet", action="store_true")
    args = ap.parse_args()

    out_root = _output_root()
    output_dir = str(args.output_dir or (out_root / "drills" / "m5")).replace("\\", "/")
    exe = sys.executable
    try:
        from tools.runtime_env import get_repo_root

        root = get_repo_root()
    except Exception:
        root = Path(__file__).resolve().parents[1]

    base_env = dict(os.environ)
    base_env["OUTPUT_DIR"] = output_dir
    base_env["EXECUTOR_MODE"] = "LIVE"
    base_env["BINANCE_TESTNET"] = "1" if args.testnet or str(base_env.get("BINANCE_TESTNET", "")).strip() in {"1", "true", "True", "YES", "yes"} else "0"
    base_env.pop("APPLY_EXECUTION_PLAN", None)
    base_env.pop("CONFIRM_EXECUTE_PLAN", None)
    base_env.pop("CONFIRM_LIVE", None)
    base_env.pop("BINANCE_FORCE_OPEN_ORDERS_FAIL", None)
    base_env.pop("BINANCE_FORCE_POSITIONS_FAIL", None)

    results: list[dict] = []

    def _ensure_ops_off():
        rc, out = _run([exe, "-m", "tools.ops_pause", "off"], env=base_env, timeout_sec=10)
        if rc != 0:
            raise SystemExit(out.strip())

    def _ensure_ops_on():
        rc, out = _run([exe, "-m", "tools.ops_pause", "on"], env=base_env, timeout_sec=10)
        if rc != 0:
            raise SystemExit(out.strip())

    def _run_executor(env: dict) -> dict:
        rc, out = _run([exe, str(root / "run_executor.py")], env=env, timeout_sec=40)
        health = _load_latest_health(output_dir)
        return {"returncode": rc, "out_tail": out[-1200:], "health": health, "blocking": _blocking_reason(health)}

    def _assert_only_reduce(res: dict):
        if res.get("blocking"):
            raise SystemExit(str(res.get("blocking")))
        health = res.get("health", {})
        if not bool(health.get("pause_entries", False)):
            raise SystemExit(f"expected pause_entries=true health={health} rc={res.get('returncode')} out_tail={res.get('out_tail')}")

    def _assert_normal(res: dict):
        if res.get("blocking"):
            raise SystemExit(str(res.get("blocking")))
        health = res.get("health", {})
        if bool(health.get("pause_entries", False)):
            raise SystemExit(f"expected pause_entries=false health={health} rc={res.get('returncode')} out_tail={res.get('out_tail')}")

    try:
        _ensure_ops_off()

        results.append(
            _case(
                "pause_entries_toggle",
                lambda: (
                    _ensure_ops_on(),
                    _assert_only_reduce(_run_executor(dict(base_env))),
                    _ensure_ops_off(),
                    _assert_normal(_run_executor(dict(base_env))),
                    {"ok": True},
                )[-1],
            )
        )

        results.append(
            _case(
                "open_orders_fetch_failed",
                lambda: (
                    _ensure_ops_off(),
                    _assert_only_reduce(_run_executor(dict(base_env, BINANCE_FORCE_OPEN_ORDERS_FAIL="1"))),
                    _ensure_ops_off(),
                    _assert_normal(_run_executor(dict(base_env))),
                    {"ok": True},
                )[-1],
            )
        )

        results.append(
            _case(
                "positions_fetch_failed",
                lambda: (
                    _ensure_ops_off(),
                    _assert_only_reduce(_run_executor(dict(base_env, BINANCE_FORCE_POSITIONS_FAIL="1"))),
                    _ensure_ops_off(),
                    _assert_normal(_run_executor(dict(base_env))),
                    {"ok": True},
                )[-1],
            )
        )
    finally:
        try:
            _ensure_ops_off()
        except Exception:
            pass

    _write_results(results)
    failed = [r for r in results if str(r.get("status", "")).upper() != "PASS"]
    raise SystemExit(0 if not failed else 2)


if __name__ == "__main__":
    main()

