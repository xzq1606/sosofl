import subprocess
import sys


def main():
    p = subprocess.run([sys.executable, "tools/milestone_check.py"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    out = (p.stdout or "").strip()
    print(out)
    if "=== Decision: GO ===" not in out:
        raise SystemExit("M5_GATE NO-GO")
    print("M5_GATE GO")


if __name__ == "__main__":
    main()

