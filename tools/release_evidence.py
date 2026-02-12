from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from pathlib import Path

from tools.runtime_env import get_output_dir


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_text(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _sha256_hex_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _parse_env_file(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in (text or "").splitlines():
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        if "=" not in s:
            continue
        k, v = s.split("=", 1)
        out[str(k).strip()] = str(v).strip()
    return out


def _read_os_release() -> dict[str, str]:
    p = Path("/etc/os-release")
    kv = _parse_env_file(_read_text(p))
    return {
        "path": p.as_posix(),
        "name": kv.get("NAME", ""),
        "pretty_name": kv.get("PRETTY_NAME", ""),
        "version_id": kv.get("VERSION_ID", ""),
    }


def _read_build_info(repo_dir: Path) -> dict:
    p = repo_dir / "build_info.json"
    if not p.exists():
        return {"present": False, "path": p.as_posix()}
    try:
        d = json.loads(_read_text(p) or "{}")
        if not isinstance(d, dict):
            d = {}
    except Exception:
        d = {}
    return {"present": True, "path": p.as_posix(), **d}


def _systemd_unit_hashes(pattern: str = "quant-sosofl-phasee-*") -> list[dict]:
    systemd_dir = Path("/etc/systemd/system")
    if not systemd_dir.exists():
        return []
    rows: list[dict] = []
    for p in sorted(systemd_dir.glob(f"{pattern}.service")) + sorted(systemd_dir.glob(f"{pattern}.timer")):
        if not p.is_file():
            continue
        try:
            h = _sha256_hex_file(p)
        except Exception:
            h = "error"
        rows.append({"path": p.as_posix(), "sha256": h, "size": int(p.stat().st_size)})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-dir", default="/opt/quant-sosofl")
    ap.add_argument("--env-file", default="/etc/quant-sosofl/env.phase_e")
    ap.add_argument("--write", default="")
    ap.add_argument("--release-id", default="")
    args = ap.parse_args(argv)

    repo_dir = Path(str(args.repo_dir)).resolve()
    env_file = Path(str(args.env_file)).resolve()
    output_dir = Path(get_output_dir())

    allow_env_keys = [
        "OUTPUT_DIR",
        "LOCK_DIR",
        "EXECUTOR_MODE",
        "ACCEPTANCE_PROFILE",
        "BINANCE_TESTNET",
        "APPLY_EXECUTION_PLAN",
        "CONFIRM_EXECUTE_PLAN",
        "PHASEE_CONTROL_PLANE_ENFORCE",
    ]
    env_kv = _parse_env_file(_read_text(env_file))
    env_selected = {k: env_kv.get(k, "") for k in allow_env_keys if k in env_kv}

    payload = {
        "ts_ms": _now_ms(),
        "schema": "release_evidence_v1",
        "release_id": str(args.release_id or "").strip() or None,
        "repo_dir": repo_dir.as_posix(),
        "build_info": _read_build_info(repo_dir),
        "python": {
            "implementation": platform.python_implementation(),
            "version": platform.python_version(),
        },
        "os_release": _read_os_release(),
        "env": {
            "env_file": env_file.as_posix(),
            "selected": env_selected,
        },
        "systemd": {
            "unit_hashes": _systemd_unit_hashes(),
        },
    }

    out = str(args.write or "").strip()
    if not out:
        tag = str(args.release_id or "").strip() or str(_now_ms())
        out = str(output_dir / "evidence" / "releases" / f"release_evidence_{tag}.json")
    out_path = Path(out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(out_path.as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

