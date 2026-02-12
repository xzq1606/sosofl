import argparse
import os
import subprocess
import sys


def _is_yes(v: str | None) -> bool:
    return str(v or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _run(label: str, argv: list[str], timeout_sec: int = 600) -> None:
    p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout_sec, env=os.environ.copy())
    out = (p.stdout or "").strip()
    if p.returncode != 0:
        if out:
            print(f"=== {label} OUTPUT ===")
            print(out)
        raise SystemExit(f"M5_GATE NO-GO: {label} rc={p.returncode}")
    if out:
        print(f"=== {label} OUTPUT ===")
        print(out)


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--testnet", action="store_true")
    g.add_argument("--mainnet", action="store_true")
    args = ap.parse_args()

    use_testnet = bool(args.testnet)
    if not args.testnet and not args.mainnet:
        use_testnet = _is_yes(os.environ.get("BINANCE_TESTNET", ""))

    if use_testnet and (not str(os.environ.get("M5_CFG", "") or "").strip()):
        os.environ["M5_CFG"] = "configs/m5_acceptance_testnet.json"

    _run("m5_strategy_report", [sys.executable, "tools/m5_strategy_report.py"], timeout_sec=600)
    argv = [sys.executable, "tools/m5_drill_runner.py"]
    if use_testnet:
        argv.append("--testnet")
    _run("m5_drill_runner", argv, timeout_sec=600)
    p = subprocess.run([sys.executable, "tools/milestone_check.py"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600, env=os.environ.copy())
    out = (p.stdout or "").strip()
    if "=== Decision: GO ===" not in out:
        if out:
            print("=== milestone_check OUTPUT ===")
            print(out)
        raise SystemExit("M5_GATE NO-GO")
    print("M5_GATE GO")


if __name__ == "__main__":
    main()
