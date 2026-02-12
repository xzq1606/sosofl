import json
from pathlib import Path


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _repo_root() -> Path:
    try:
        from tools.runtime_env import get_repo_root

        return get_repo_root()
    except Exception:
        return Path(__file__).resolve().parents[1]


def _parse_env_file(text: str) -> dict:
    out = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def main() -> int:
    root = _repo_root()
    sysd = root / "deploy" / "systemd"
    env_example = sysd / "env.example"
    if not env_example.exists():
        print(f"PROD_ENV_COMPLIANCE FAIL: missing {env_example.as_posix()}")
        return 2
    env = _parse_env_file(_read_text(env_example))
    out_dir = str(env.get("OUTPUT_DIR", "") or "").strip()
    strict = str(env.get("OUTPUT_DIR_STRICT", "") or "").strip()
    lock_dir = str(env.get("LOCK_DIR", "") or "").strip()
    if not out_dir.startswith("/"):
        print(f"PROD_ENV_COMPLIANCE FAIL: env.example OUTPUT_DIR not absolute: {out_dir!r}")
        return 2
    if strict not in {"1", "TRUE", "true", "YES", "yes"}:
        print(f"PROD_ENV_COMPLIANCE FAIL: env.example OUTPUT_DIR_STRICT not enabled: {strict!r}")
        return 2
    if lock_dir != out_dir:
        print(f"PROD_ENV_COMPLIANCE FAIL: env.example LOCK_DIR must equal OUTPUT_DIR: {lock_dir!r} vs {out_dir!r}")
        return 2

    required_substrings = [
        "Environment=PYTHONDONTWRITEBYTECODE=1",
        "ExecStart=/usr/bin/flock -n",
        "ProtectSystem=strict",
        f"ReadWritePaths={out_dir}",
    ]
    service_files = sorted(sysd.glob("*.service"))
    if not service_files:
        print("PROD_ENV_COMPLIANCE FAIL: no systemd .service files found")
        return 2
    bad = []
    for p in service_files:
        txt = _read_text(p)
        has_envfile = ("EnvironmentFile=/etc/quant-sosofl/env" in txt) or ("EnvironmentFile=-/etc/quant-sosofl/env" in txt)
        if not has_envfile:
            bad.append({"file": p.name, "missing": "EnvironmentFile=/etc/quant-sosofl/env"})
        for k in required_substrings:
            if k not in txt:
                bad.append({"file": p.name, "missing": k})
    if bad:
        print("PROD_ENV_COMPLIANCE FAIL: systemd templates missing hardening/settings")
        print(json.dumps(bad, ensure_ascii=False, indent=2))
        return 2
    print("PROD_ENV_COMPLIANCE OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
