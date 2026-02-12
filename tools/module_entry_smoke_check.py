import json
from pathlib import Path


def _repo_root() -> Path:
    try:
        from tools.runtime_env import get_repo_root

        return get_repo_root()
    except Exception:
        return Path(__file__).resolve().parents[1]


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _scan_files(files: list[Path]) -> list[dict]:
    bad = []
    for p in files:
        t = _read_text(p)
        if not t:
            continue
        if p.suffix.lower() != ".ps1" and "PYTHONPATH" in t:
            bad.append({"file": p.as_posix(), "reason": "contains_PYTHONPATH"})
        if "tools/" in t and ".py" in t:
            if "python -m tools." not in t:
                bad.append({"file": p.as_posix(), "reason": "possible_script_mode_tools_py"})
        if "tools\\" in t and ".py" in t:
            bad.append({"file": p.as_posix(), "reason": "windows_tools_py_invocation"})
    return bad


def main() -> int:
    root = _repo_root()
    targets = []
    targets += list((root / "deploy" / "systemd").glob("*.service"))
    targets += list((root / "scripts").glob("*.sh"))
    targets += list((root / "scripts").glob("*.ps1"))
    bad = _scan_files(targets)
    if bad:
        print("MODULE_ENTRY_SMOKE FAIL")
        print(json.dumps(bad, ensure_ascii=False, indent=2))
        return 2
    print("MODULE_ENTRY_SMOKE OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
