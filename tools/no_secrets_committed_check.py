import json
import os
from pathlib import Path


def _repo_root() -> Path:
    try:
        from tools.runtime_env import get_repo_root

        return get_repo_root()
    except Exception:
        return Path(__file__).resolve().parents[1]


def _is_example_secret_file(p: Path) -> bool:
    return ".example." in p.name


def _looks_like_placeholder(v: str) -> bool:
    s = (v or "").strip()
    if not s:
        return True
    upper = s.upper()
    if upper.startswith("YOUR_") or upper.startswith("PASTE_"):
        return True
    if s.startswith("<") and s.endswith(">"):
        return True
    return False


def _scan_secrets_dir(secrets_dir: Path) -> list[str]:
    problems: list[str] = []
    if not secrets_dir.exists():
        return problems
    for p in sorted(secrets_dir.rglob("*")):
        if p.is_dir():
            continue
        rel = p.relative_to(secrets_dir.parent).as_posix()
        if _is_example_secret_file(p):
            continue
        problems.append(f"non-example secret file present: {rel}")
    return problems


def _scan_known_example_json(p: Path) -> list[str]:
    problems: list[str] = []
    if not p.exists():
        return problems
    try:
        data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return problems
    if not isinstance(data, dict):
        return problems
    for k, v in data.items():
        if not isinstance(v, str):
            continue
        if k.upper() in {"BINANCE_API_KEY", "BINANCE_API_SECRET"}:
            if not _looks_like_placeholder(v):
                problems.append(f"{p.as_posix()}: {k} should be placeholder in example file")
    return problems


def main() -> int:
    root = _repo_root()
    problems: list[str] = []

    problems += _scan_secrets_dir(root / "secrets")
    problems += _scan_known_example_json(root / "secrets" / "binance.example.json")
    problems += _scan_known_example_json(root / "docs" / "binance_secrets.example.json")

    if problems:
        print("NO_SECRETS_COMMITTED FAIL")
        for p in problems:
            print(f"- {p}")
        return 2
    print("NO_SECRETS_COMMITTED OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

