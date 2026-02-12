import argparse
import os
import subprocess
import sys
from pathlib import Path
import re


def _repo_root() -> Path:
    try:
        from tools.runtime_env import get_repo_root

        return get_repo_root()
    except Exception:
        return Path(__file__).resolve().parents[1]


def _git(root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(root),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def _git_available(root: Path) -> bool:
    p = _git(root, ["rev-parse", "--show-toplevel"])
    return p.returncode == 0


def _changed_paths(root: Path) -> list[str]:
    paths: set[str] = set()
    for args in (["diff", "--name-only"], ["diff", "--name-only", "--cached"]):
        p = _git(root, args)
        if p.returncode != 0:
            continue
        for line in (p.stdout or "").splitlines():
            s = line.strip().replace("\\", "/")
            if s:
                paths.add(s)
    p = _git(root, ["ls-files", "--others", "--exclude-standard"])
    if p.returncode == 0:
        for line in (p.stdout or "").splitlines():
            s = line.strip().replace("\\", "/")
            if s:
                paths.add(s)
    return sorted(paths)


def _is_doc_path(p: str) -> bool:
    if p == "mkdocs.yml":
        return True
    if p.startswith("docs/"):
        return True
    if p.startswith(".qoder/repowiki/"):
        return True
    return False


def _is_ignored_path(p: str) -> bool:
    if p.startswith(".site/"):
        return True
    if p.startswith(".venv/"):
        return True
    return False


def _is_recent_changes_doc(p: str) -> bool:
    return bool(re.match(r"^docs/handover/14_recent_changes_[0-9]{4}-[0-9]{2}-[0-9]{2}\.md$", str(p or "")))


def _is_code_or_config_path(p: str) -> bool:
    s = str(p or "")
    if not s:
        return False
    if s.startswith(("src/", "tools/", "configs/", "deploy/", "scripts/", "tests/")):
        return True
    if s.startswith("run_") and s.endswith(".py"):
        return True
    if s in {
        "pyproject.toml",
        "requirements.txt",
        "requirements-dev.txt",
        "requirements_freeze.txt",
        "Pipfile",
        "Pipfile.lock",
        "poetry.lock",
        "setup.cfg",
        "setup.py",
    }:
        return True
    return False


def _is_phasee_or_ops_doc(p: str) -> bool:
    s = str(p or "")
    if s.startswith("docs/phase_e_"):
        return True
    if s in {"docs/ops_runbook.md", "docs/ops_oneclick_tools.md", "docs/quantctl.md"}:
        return True
    if s.startswith("docs/onboarding/") and "gates" in s:
        return True
    return False


def _is_critical_code_path(p: str) -> bool:
    s = str(p or "")
    if s.startswith("tools/phase_e_"):
        return True
    if s in {"tools/m14_profitability_check.py", "tools/decision_bundle_registry.py", "tools/research_stat_gate_report.py"}:
        return True
    if s.startswith("configs/phase_e_") or s.startswith("configs/m14_"):
        return True
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--root", default="")
    args = parser.parse_args(argv)

    strict = args.strict or os.environ.get("DOCS_SYNC_STRICT", "").strip() in {"1", "true", "TRUE", "yes", "YES"}

    root = Path(str(args.root or "").strip()).resolve() if str(args.root or "").strip() else _repo_root()
    if not _git_available(root):
        print("DOCS_SYNC_CHECK SKIP (no git repo detected)")
        return 0

    changed = [p for p in _changed_paths(root) if not _is_ignored_path(p)]
    if not changed:
        print("DOCS_SYNC_CHECK OK (no local changes)")
        return 0

    doc_changed = any(_is_doc_path(p) for p in changed)
    non_doc_changed = [p for p in changed if not _is_doc_path(p)]
    if not non_doc_changed:
        print("DOCS_SYNC_CHECK OK (docs-only change)")
        return 0

    recent_changes_touched = any(_is_recent_changes_doc(p) for p in changed)
    phasee_or_ops_doc_touched = any(_is_phasee_or_ops_doc(p) for p in changed)
    code_or_config_changed = any(_is_code_or_config_path(p) for p in non_doc_changed)
    doc_non_recent_touched = any(_is_doc_path(p) and (not _is_recent_changes_doc(p)) for p in changed)

    if code_or_config_changed:
        missing: list[str] = []
        if not recent_changes_touched:
            missing.append("docs/handover/14_recent_changes_YYYY-MM-DD.md")
        if not doc_non_recent_touched:
            missing.append("at least one additional docs/* runbook/ADR (beyond recent_changes)")
        if missing:
            print("DOCS_SYNC_CHECK FAIL")
            print("- code/config changes detected; required docs sync items are missing:")
            for m in missing:
                print(f"- missing: {m}")
            for p in non_doc_changed[:20]:
                print(f"- changed: {p}")
            if len(non_doc_changed) > 20:
                print(f"- changed: ... (and {len(non_doc_changed) - 20} more)")
            if not phasee_or_ops_doc_touched:
                print("- hint: update the relevant Phase E / ops runbook under docs/ (and add recent_changes entry)")
            return 2
        print("DOCS_SYNC_CHECK OK (docs updated alongside code)")
        return 0
    if doc_changed:
        if not recent_changes_touched:
            print("DOCS_SYNC_CHECK WARN")
            print("- non-doc changes detected, but no docs/handover/14_recent_changes_YYYY-MM-DD.md update was found")
            for p in non_doc_changed[:20]:
                print(f"- changed: {p}")
            if len(non_doc_changed) > 20:
                print(f"- changed: ... (and {len(non_doc_changed) - 20} more)")
            if not phasee_or_ops_doc_touched:
                print("- suggestion: also update the relevant Phase E / ops runbook under docs/")
            if strict:
                return 2
            return 0
        print("DOCS_SYNC_CHECK OK (docs updated alongside non-doc changes)")
        return 0

    print("DOCS_SYNC_CHECK WARN")
    print("- non-doc changes detected, but no docs/ or mkdocs.yml changes were found")
    for p in non_doc_changed[:20]:
        print(f"- changed: {p}")
    if len(non_doc_changed) > 20:
        print(f"- changed: ... (and {len(non_doc_changed) - 20} more)")
    print("- suggestion: update docs/README.md or the relevant runbook/handover/ADR, or explicitly state 'no docs update needed' in your handoff capsule")
    if strict:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
