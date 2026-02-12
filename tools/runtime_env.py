import json
import os
from pathlib import Path


def get_repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def get_output_dir(env: dict | None = None, default: str = "reports") -> str:
    e = env if env is not None else os.environ
    v = str(e.get("OUTPUT_DIR", default) or default).strip() or default
    return v


def get_lock_dir(env: dict | None = None) -> str:
    e = env if env is not None else os.environ
    v = str(e.get("LOCK_DIR", "") or "").strip()
    if v:
        return v
    out = get_output_dir(env=e)
    p = Path(out)
    if p.is_absolute():
        return str(p)
    return str(get_repo_root() / ".locks")


def get_state_dir(env: dict | None = None) -> str:
    e = env if env is not None else os.environ
    v = str(e.get("PHASEE_STATE_DIR", "") or "").strip()
    if v:
        return v
    if Path("/var/lib/quant-sosofl").exists():
        return "/var/lib/quant-sosofl/phase_e_state"
    return get_output_dir(env=e)


def require_output_dir(env: dict | None = None) -> str:
    e = env if env is not None else os.environ
    strict = is_yes(e.get("OUTPUT_DIR_STRICT"))
    v = str(e.get("OUTPUT_DIR", "") or "").strip()
    if not strict:
        return v or get_output_dir(env=e)
    if not v:
        raise ValueError("OUTPUT_DIR_STRICT=1 requires OUTPUT_DIR")
    p = Path(v)
    if not p.is_absolute():
        raise ValueError(f"OUTPUT_DIR must be absolute in strict mode: {v}")
    try:
        repo_root = get_repo_root().resolve()
        out_resolved = p.resolve()
        if repo_root == out_resolved or repo_root in out_resolved.parents:
            allowed = (repo_root / "reports").resolve()
            if not (out_resolved == allowed or allowed in out_resolved.parents):
                raise ValueError(f"OUTPUT_DIR must be under {allowed} in strict mode: {v}")
    except Exception as ex:
        raise ValueError(f"invalid OUTPUT_DIR in strict mode: {v}") from ex
    return v


def resolve_cfg_path(path: str, env: dict | None = None) -> str:
    p = str(path or "").strip()
    if not p:
        return ""
    pp = Path(p)
    if pp.is_absolute():
        return str(pp)
    return str(get_repo_root() / pp)


def load_profile(name: str) -> dict:
    try:
        root = get_repo_root()
        p = root / "configs" / "profiles" / f"{name}.json"
        if not p.exists():
            return {}
        obj = json.loads(p.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def get_profile_env(profile_name: str | None) -> dict:
    if not profile_name:
        return {}
    prof = load_profile(profile_name)
    env = prof.get("env", {}) if isinstance(prof.get("env", {}), dict) else {}
    return env or {}


def apply_env_overlay(base_env: dict, overlay_env: dict, override_existing: bool = False) -> dict:
    merged = dict(base_env)
    for k, v in (overlay_env or {}).items():
        if v is None:
            continue
        key = str(k)
        val = str(v)
        if not override_existing:
            cur = str(merged.get(key, "") or "").strip()
            if cur:
                continue
        merged[key] = val
    return merged
