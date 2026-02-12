from __future__ import annotations

import json
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(_read_text(path))
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def _safe_int(x: object, default: int = 0) -> int:
    try:
        return int(float(x)) if isinstance(x, (int, float)) else int(str(x).strip())
    except Exception:
        return int(default)


def eval_guardrails(out_dir: Path, cfg_path: Path) -> dict:
    out_dir = Path(out_dir).resolve()
    cfg = _read_json(Path(cfg_path).resolve())
    items_cfg = cfg.get("items", {}) if isinstance(cfg.get("items", {}), dict) else {}
    now = _now_ms()

    items: dict[str, dict] = {}
    ok_all = True
    for name, c in items_cfg.items():
        if not isinstance(name, str) or not name.strip():
            continue
        if not isinstance(c, dict):
            continue
        rel = str(c.get("path", "") or "").strip()
        if not rel:
            continue
        p = out_dir / rel
        max_age_sec = _safe_int(c.get("max_age_sec", 3600), 3600)
        ts_field = str(c.get("ts_field", "ts_ms") or "ts_ms")
        required_fields = c.get("required_fields", []) if isinstance(c.get("required_fields", []), list) else []

        obj = _read_json(p)
        present = p.exists()
        ts_ms = _safe_int(obj.get(ts_field, 0), 0) if isinstance(obj, dict) else 0
        age_sec = (float(now - ts_ms) / 1000.0) if ts_ms > 0 else None
        fresh = bool(ts_ms > 0 and age_sec is not None and float(age_sec) <= float(max_age_sec))
        missing = []
        if isinstance(obj, dict):
            for k in required_fields:
                kk = str(k or "").strip()
                if kk and kk not in obj:
                    missing.append(kk)

        status = "OK"
        reason = ""
        if not present:
            status, reason = "MISSING", "missing_file"
        elif missing:
            status, reason = "INVALID", "missing_fields"
        elif not fresh:
            status, reason = "STALE", f"age_sec>{int(max_age_sec)}"

        ok = bool(status == "OK")
        items[name] = {
            "ok": ok,
            "status": status,
            "reason": reason,
            "path": p.as_posix(),
            "ts_ms": ts_ms or None,
            "age_sec": age_sec,
            "max_age_sec": int(max_age_sec),
            "ts_field": ts_field,
            "missing_fields": missing,
        }
        if not ok:
            ok_all = False

    return {
        "ts_ms": now,
        "output_dir": out_dir.as_posix(),
        "cfg_path": Path(cfg_path).resolve().as_posix(),
        "ok": bool(ok_all),
        "items": items,
    }

