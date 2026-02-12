import os
import re
import subprocess
import sys
from pathlib import Path


_HIGH_RISK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA|EC|OPENSSH|PRIVATE) KEY-----")),
    ("aws_access_key_id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b")),
    ("telegram_bot_token", re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}\b")),
]


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _iter_doc_files(docs_dir: Path) -> list[Path]:
    return sorted([p for p in docs_dir.rglob("*") if p.is_file() and p.suffix.lower() in {".md", ".markdown"}])


def _check_key_pages(docs_dir: Path) -> list[str]:
    required = [
        "README.md",
        "at_a_glance.md",
        "artifacts/index.md",
        "glossary.md",
        "llm/quickstart.md",
        "handover/README.md",
        "phase_e_handover_one_pager.md",
        "onboarding/README.md",
        "facts/README.md",
        "evidence/decision_bundle_and_refs.md",
        "strategy/short_selling_playbook.md",
        "handoff_templates/decision_log.md",
        "handoff_templates/handoff_pack.md",
        "handoff_templates/postmortem.md",
    ]
    missing: list[str] = []
    for rel in required:
        p = docs_dir / rel
        if not p.exists():
            missing.append(rel)
    return missing


def _scan_secrets(files: list[Path]) -> list[str]:
    hits: list[str] = []
    for p in files:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            hits.append(f"read_error: {p}: {e}")
            continue
        for name, pat in _HIGH_RISK_PATTERNS:
            if pat.search(text):
                hits.append(f"{name}: {p}")
    return hits


def _run_mkdocs_strict(repo_dir: Path) -> list[str]:
    try:
        __import__("mkdocs")
    except Exception:
        return []

    p = subprocess.run(
        [sys.executable, "-m", "mkdocs", "build", "--strict"],
        cwd=str(repo_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if p.returncode == 0:
        return []
    out = (p.stdout or "").strip()
    return [out if out else "mkdocs_build_failed"]


def main() -> int:
    repo_dir = _repo_root()
    docs_dir = repo_dir / "docs"
    if not docs_dir.exists():
        print("missing_docs_dir=docs")
        return 1

    missing = _check_key_pages(docs_dir)
    if missing:
        print("missing_key_pages:")
        for rel in missing:
            print(f"  - {rel}")
        return 1

    files = _iter_doc_files(docs_dir)
    hits = _scan_secrets(files)
    if hits:
        print("high_risk_secret_patterns_found:")
        for h in hits:
            print(f"  - {h}")
        return 1

    mkdocs_errors = _run_mkdocs_strict(repo_dir)
    if mkdocs_errors:
        print("mkdocs_strict_failed:")
        for e in mkdocs_errors:
            print(e)
        return 1

    print("docs_qa_ok=1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
