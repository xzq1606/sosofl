import sys
from pathlib import Path


def _iter_files(root: Path) -> list[Path]:
    out: list[Path] = []
    for glob in ["*.py", "*.ps1"]:
        out.extend(root.rglob(glob))
    return out


def _is_ignored(p: Path) -> bool:
    parts = {x.lower() for x in p.parts}
    if ".venv" in parts:
        return True
    if "__pycache__" in parts:
        return True
    if "docs" in parts:
        return True
    if p.name == "no_reports_hardcode_check.py":
        return True
    return False


def _check_text(path: Path, text: str) -> list[str]:
    bad: list[str] = []
    if path.suffix.lower() == ".py":
        needles = ['Path("reports")', "Path('reports')", 'Path("reports/', "Path('reports/"]
        for n in needles:
            if n in text:
                bad.append(n)
        if "reports/" in text:
            bad.append("reports/")
    elif path.suffix.lower() == ".ps1":
        if "reports\\" in text:
            bad.append("reports\\\\")
        if "reports/" in text:
            bad.append("reports/")
    return sorted(set(bad))


def main() -> int:
    try:
        from tools.runtime_env import get_repo_root

        root = get_repo_root()
    except Exception:
        root = Path(__file__).resolve().parents[1]
    violations: list[tuple[str, int, str]] = []
    for p in _iter_files(root):
        if _is_ignored(p):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        bad = _check_text(p, text)
        if not bad:
            continue
        violations.append((p.as_posix(), 0, ",".join(bad)))
    if violations:
        for fp, ln, why in violations:
            print(f"NO_REPORTS_HARDCODE FAIL: {fp} {why}")
        return 2
    print("NO_REPORTS_HARDCODE OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
