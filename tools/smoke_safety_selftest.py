import os
import subprocess
import sys


def main():
    argv = [sys.executable, "tools/testnet_live_smoke.py"]
    env = dict(os.environ)
    for k in ["BINANCE_TESTNET", "EXECUTOR_MODE", "EXECUTION_MODE", "CONFIRM_EXECUTE_PLAN", "CONFIRM_LIVE"]:
        env.pop(k, None)
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    out = (p.stdout or "").strip()
    expected = [
        "Refusing live smoke without BINANCE_TESTNET=1",
        "Refusing live smoke without EXECUTOR_MODE=live",
        "Refusing live smoke without CONFIRM_EXECUTE_PLAN=1 (or CONFIRM_LIVE=1)",
    ]
    ok = any(x in out for x in expected) and int(p.returncode) != 0
    if not ok:
        raise SystemExit(f"SMOKE_SAFETY_SELFTEST FAIL: rc={p.returncode} out={out[-400:]}")
    print("SMOKE_SAFETY_SELFTEST PASS")


if __name__ == "__main__":
    main()

