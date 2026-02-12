import argparse
import json
import os
from pathlib import Path


def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")


def _required_files() -> list[str]:
    return [
        "run_daily_pipeline.py",
        "run_universe_rank.py",
        "run_trade_plan.py",
        "run_daily_instructions.py",
        "run_execution_plan.py",
        "run_executor.py",
        "configs/m5_acceptance.json",
        "configs/m14_acceptance.json",
        "configs/risk_policy.json",
        "docs/milestone_checklist.md",
        "docs/ops_runbook.md",
        "docs/event_schema.md",
        "tools/milestone_check.py",
        "tools/production_gate.py",
        "tools/fast_gate.py",
        "tools/m5_gate.py",
        "tools/m6_soak_check.py",
        "tools/m7_risk_policy_check.py",
        "tools/m8_ops_check.py",
        "tools/m14_profitability_check.py",
        "tools/ops_pause.py",
        "tools/flatten_positions_not_in_plan.py",
        "src/core/backtest_engine.py",
        "src/reporting/accountant.py",
    ]


def _orphan_pyc(root: Path) -> list[str]:
    out = []
    for p in root.rglob("*.pyc"):
        if "__pycache__" not in p.parts:
            continue
        rel = p.relative_to(root).as_posix()
        stem = p.name.split(".cpython-")[0]
        src = p.parent.parent / f"{stem}.py"
        if not src.exists():
            out.append(rel)
    return sorted(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true")
    args = ap.parse_args()

    try:
        from tools.runtime_env import get_repo_root

        root = get_repo_root()
    except Exception:
        root = Path(__file__).resolve().parents[1]
    missing = []
    for rel in _required_files():
        if not (root / rel).exists():
            missing.append(rel)

    orphan = _orphan_pyc(root)
    report = {
        "missing_files": missing,
        "orphan_pyc": orphan,
        "root": str(root),
    }
    out_root = _output_root()
    out_root.mkdir(parents=True, exist_ok=True)
    out = out_root / "workspace_sanity.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"WROTE {out.as_posix()} missing={len(missing)} orphan_pyc={len(orphan)}")

    if args.strict and (missing or orphan):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
