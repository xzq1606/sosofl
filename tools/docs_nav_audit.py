import fnmatch
import os
import re
import sys
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _read_text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def _extract_md_refs_from_mkdocs(mkdocs_yml: str) -> set[str]:
    refs = set()
    for m in re.finditer(r"(?P<path>[^\s\"']+\.md)\b", _strip_mkdocs_comments(mkdocs_yml or "")):
        refs.add(m.group("path").replace("\\", "/").lstrip("/"))
    return refs


def _strip_mkdocs_comments(text: str) -> str:
    out_lines = []
    for raw in text.splitlines():
        s = raw.lstrip()
        if not s or s.startswith("#"):
            continue
        in_single = False
        in_double = False
        cut = len(raw)
        for i, ch in enumerate(raw):
            if ch == "'" and not in_double:
                in_single = not in_single
            elif ch == '"' and not in_single:
                in_double = not in_double
            elif ch == "#" and not in_single and not in_double:
                cut = i
                break
        out_lines.append(raw[:cut])
    return "\n".join(out_lines)


def _load_allowlist(repo_dir: Path) -> list[str]:
    p = repo_dir / "docs" / "not_in_nav_allowlist.txt"
    if not p.exists():
        return []
    lines = []
    for raw in _read_text(p).splitlines():
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        lines.append(s.replace("\\", "/").lstrip("/"))
    return lines


def _is_allowed(rel: str, patterns: list[str]) -> bool:
    for pat in patterns:
        if fnmatch.fnmatch(rel, pat):
            return True
    return False


def main() -> int:
    repo_dir = _repo_root()
    mkdocs = repo_dir / "mkdocs.yml"
    docs_dir = repo_dir / "docs"

    if not mkdocs.exists() or not docs_dir.exists():
        print("DOCS_NAV_AUDIT SKIP")
        return 0

    nav_refs = _extract_md_refs_from_mkdocs(_read_text(mkdocs))
    missing = []
    for rel in sorted(nav_refs):
        if not (docs_dir / rel).exists():
            missing.append(rel)

    allowlist = _load_allowlist(repo_dir)
    all_docs = sorted([p for p in docs_dir.rglob("*.md") if p.is_file()])
    not_in_nav = []
    for p in all_docs:
        rel = p.relative_to(docs_dir).as_posix()
        if rel in nav_refs:
            continue
        if _is_allowed(rel, allowlist):
            continue
        not_in_nav.append(rel)

    if missing:
        print("DOCS_NAV_AUDIT FAIL")
        print("missing_in_fs:")
        for rel in missing:
            print(f"  - {rel}")
        return 2

    if not_in_nav:
        print("DOCS_NAV_AUDIT WARN")
        print(f"not_in_nav_count={len(not_in_nav)}")
        head = int(os.environ.get("DOCS_NAV_AUDIT_HEAD", "60") or "60")
        for rel in not_in_nav[: max(0, head)]:
            print(f"  - {rel}")
        return 0

    print("DOCS_NAV_AUDIT OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
