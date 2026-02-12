import argparse
import subprocess
import sys
import time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="quant-sosofl-server")
    ap.add_argument("--attempts", default="5")
    ap.add_argument("--timeout", default="15")
    ap.add_argument("--use-stable-kex", action="store_true")
    args = ap.parse_args()

    try:
        attempts = int(args.attempts)
    except Exception:
        attempts = 5
    try:
        timeout = int(args.timeout)
    except Exception:
        timeout = 15

    host = str(args.host or "").strip()
    if not host:
        raise SystemExit("missing --host")

    ok = 0
    fail = 0
    for i in range(attempts):
        argv = [
            "ssh",
            "-o",
            f"ConnectTimeout={timeout}",
            "-o",
            "ConnectionAttempts=1",
            "-o",
            "BatchMode=yes",
            "-o",
            "ServerAliveInterval=5",
            "-o",
            "ServerAliveCountMax=1",
        ]
        if bool(args.use_stable_kex):
            argv += ["-o", "KexAlgorithms=curve25519-sha256", "-o", "HostKeyAlgorithms=ssh-ed25519", "-o", "IPQoS=throughput"]
        argv += [host, "echo", "ok"]

        t0 = time.time()
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        dt_ms = int((time.time() - t0) * 1000)
        out = (p.stdout or "").strip()
        if p.returncode == 0 and out.endswith("ok"):
            ok += 1
            print(f"attempt={i+1}/{attempts} PASS ms={dt_ms}")
        else:
            fail += 1
            tail = out[-400:].replace("\r", "")
            print(f"attempt={i+1}/{attempts} FAIL ms={dt_ms} rc={p.returncode} tail={tail}")
    if fail > 0:
        raise SystemExit(f"SSH_PROBE FAIL ok={ok} fail={fail}")
    print(f"SSH_PROBE PASS ok={ok} fail={fail}")


if __name__ == "__main__":
    sys.exit(main())
