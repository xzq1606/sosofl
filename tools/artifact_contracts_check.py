from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _safe_int(x: object, default: int = 0) -> int:
    try:
        return int(float(x)) if isinstance(x, (int, float)) else int(str(x).strip())
    except Exception:
        return int(default)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> tuple[dict, bool]:
    if not path.exists():
        return {}, False
    try:
        obj = json.loads(_read_text(path))
    except Exception:
        return {}, True
    return (obj if isinstance(obj, dict) else {}), False


def _append_jsonl(path: Path, obj: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    except Exception:
        return


def _event_sig(fails: list[dict]) -> str:
    parts = []
    for f in fails:
        if not isinstance(f, dict):
            continue
        parts.append(
            "|".join(
                [
                    str(f.get("name", "") or ""),
                    str(f.get("status", "") or ""),
                    str(f.get("reason", "") or ""),
                    str(f.get("path", "") or ""),
                ]
            )
        )
    return "\n".join(sorted([p for p in parts if p.strip()]))


def _should_emit_alerts(state_path: Path, sig: str, *, min_interval_sec: int) -> bool:
    prev, corrupt = _read_json(state_path)
    if corrupt:
        prev = {}
    prev_sig = str(prev.get("sig", "") or "")
    prev_ts = _safe_int(prev.get("ts_ms", 0), 0)
    now = _now_ms()
    if sig and sig == prev_sig and prev_ts > 0 and (now - prev_ts) < int(min_interval_sec) * 1000:
        return False
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps({"ts_ms": now, "sig": sig}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return True


def build_report(output_dir: str, cfg_path: str) -> dict:
    out_dir = Path(str(output_dir)).resolve()
    cfg, _ = _read_json(Path(cfg_path).resolve())
    contracts = cfg.get("contracts", []) if isinstance(cfg.get("contracts", []), list) else []
    now = _now_ms()
    rows: list[dict] = []
    fails: list[dict] = []

    for c in contracts:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name", "") or "").strip()
        rel = str(c.get("path", "") or "").strip()
        if not name or not rel:
            continue
        p = out_dir / rel
        optional = bool(c.get("optional", False))
        max_age_sec = _safe_int(c.get("max_age_sec", 1800), 1800)
        ts_field = str(c.get("ts_field", "ts_ms") or "ts_ms")
        required = c.get("required_fields", []) if isinstance(c.get("required_fields", []), list) else []

        obj, corrupt = _read_json(p)
        present = p.exists()
        ts = _safe_int(obj.get(ts_field, 0), 0) if isinstance(obj, dict) else 0
        age_sec = (float(now - ts) / 1000.0) if ts > 0 else None
        fresh = bool(ts > 0 and age_sec is not None and float(age_sec) <= float(max_age_sec))

        missing_fields = []
        if isinstance(obj, dict):
            for k in required:
                kk = str(k or "").strip()
                if kk and kk not in obj:
                    missing_fields.append(kk)

        status = "OK"
        reason = ""
        if not present:
            if optional:
                status, reason = "OK", "optional_missing"
            else:
                status, reason = "MISSING", "missing_file"
        elif corrupt:
            status, reason = "INVALID", "invalid_json"
        elif missing_fields:
            status, reason = "INVALID", "missing_fields"
        elif not fresh:
            status, reason = "STALE", f"age_sec>{int(max_age_sec)}"

        row = {
            "name": name,
            "path": p.as_posix(),
            "present": bool(present),
            "status": status,
            "reason": reason,
            "ts_ms": ts or None,
            "age_sec": age_sec,
            "max_age_sec": int(max_age_sec),
            "ts_field": ts_field,
            "missing_fields": missing_fields,
        }
        rows.append(row)
        if status != "OK":
            fails.append(row)

    ok = not bool(fails)
    return {
        "ts_ms": now,
        "output_dir": out_dir.as_posix(),
        "cfg_path": Path(cfg_path).resolve().as_posix(),
        "ok": bool(ok),
        "rows": rows,
        "failed": fails,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/phase_e_artifact_contracts.json")
    ap.add_argument("--out-json", default="")
    ap.add_argument("--min-alert-interval-sec", type=int, default=1800)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "/var/lib/quant-sosofl/phase_e_current"
    out_dir = Path(output_dir).resolve()
    cfg_path = str(args.cfg or "").strip() or "configs/phase_e_artifact_contracts.json"

    rep = build_report(str(out_dir), str(cfg_path))
    out_json = Path(str(args.out_json)).resolve() if str(args.out_json or "").strip() else (out_dir / "artifact_contracts_report.json")
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    fails = rep.get("failed", []) if isinstance(rep.get("failed", []), list) else []
    sig = _event_sig(fails)
    state_path = out_dir / "artifact_contracts_state.json"
    emit = _should_emit_alerts(state_path, sig, min_interval_sec=int(args.min_alert_interval_sec))
    if emit and fails:
        _append_jsonl(
            out_dir / "alerts.jsonl",
            {
                "ts_ms": _now_ms(),
                "kind": "artifact_contracts",
                "severity": "CRITICAL",
                "status": "FAIL",
                "note": "missing_or_stale_artifacts",
                "failed": fails,
                "report": out_json.as_posix(),
            },
        )

    print(json.dumps({"ok": True, "report": out_json.as_posix(), "contracts_ok": bool(rep.get("ok", False))}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
