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


def _has_lock_line_using_output_dir(text: str) -> bool:
    for raw in (text or "").splitlines():
        line = raw.strip()
        if ".lock" not in line:
            continue
        if "get_output_dir" in line:
            return True
        if "OUTPUT_DIR" in line and "LOCK_DIR" not in line:
            return True
    return False


def main() -> int:
    root = _repo_root()
    targets = [
        root / "run_executor_loop.py",
        root / "tools" / "fast_gate.py",
        root / "tools" / "supervisor.py",
    ]
    missing = []
    bad = []
    for p in targets:
        if not p.exists():
            missing.append(p.as_posix())
            continue
        txt = _read_text(p)
        if "get_lock_dir" not in txt:
            bad.append({"file": p.name, "reason": "missing get_lock_dir usage"})
            continue
        if _has_lock_line_using_output_dir(txt):
            bad.append({"file": p.name, "reason": "lock path appears to depend on OUTPUT_DIR/get_output_dir"})
    if missing:
        print("LOCK_CONTRACT FAIL: missing files")
        for x in missing:
            print(x)
        return 2
    if bad:
        print("LOCK_CONTRACT FAIL")
        for item in bad:
            print(f"{item['file']}: {item['reason']}")
        return 2
    print("LOCK_CONTRACT OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

