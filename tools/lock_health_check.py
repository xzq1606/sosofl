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


def main() -> int:
    root = _repo_root()
    sysd = root / "deploy" / "systemd"
    env_example = sysd / "env.example"
    supervisor_unit = sysd / "quant-sosofl-supervisor.service"
    bad = []

    if not env_example.exists():
        bad.append({"file": str(env_example), "missing": "file"})
    else:
        txt = _read_text(env_example)
        if "LOCK_DIR=" not in txt:
            bad.append({"file": env_example.name, "missing": "LOCK_DIR"})

    if not supervisor_unit.exists():
        bad.append({"file": str(supervisor_unit), "missing": "file"})
    else:
        txt = _read_text(supervisor_unit)
        if "/usr/bin/flock -n" not in txt:
            bad.append({"file": supervisor_unit.name, "missing": "flock"})
        if "supervisor.systemd.lock" not in txt:
            bad.append({"file": supervisor_unit.name, "missing": "supervisor.systemd.lock"})

    if bad:
        print("LOCK_HEALTH FAIL")
        print(json.dumps(bad, ensure_ascii=False, indent=2))
        return 2
    print("LOCK_HEALTH OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

