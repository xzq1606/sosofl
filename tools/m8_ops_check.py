from pathlib import Path


def main():
    required = [
        "docs/ops_runbook.md",
        "docs/milestone_checklist.md",
        "tools/production_gate.py",
        "tools/milestone_check.py",
    ]
    missing = [p for p in required if not Path(p).exists()]
    if missing:
        raise SystemExit(f"M8_OPS NO-GO: missing={missing}")
    print("M8_OPS PASS")


if __name__ == "__main__":
    main()

