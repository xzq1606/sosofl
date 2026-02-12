from __future__ import annotations

import argparse
import json
import os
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


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _to_int(x: object, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return int(default)


def _render_md(rep: dict) -> str:
    lines = [
        "# JSONL Budget Summary",
        "",
        f"- ts_ms: {rep.get('ts_ms')}",
        f"- status: {rep.get('status')}",
        "",
        "## Why",
        *([f"- {x}" for x in (rep.get('reasons') or [])] or ["- (none)"]),
        "",
        "## Files",
    ]
    for f in rep.get("files", []) or []:
        if not isinstance(f, dict):
            continue
        lines.append(f"- {f.get('name')}: {f.get('size_mb')}MB (present={f.get('present')})")
    lines.append("")
    return "\n".join(lines)


def build_report(output_dir: str, cfg_path: str) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    mode = str(cfg.get("mode", "observe") or "observe").strip().lower() or "observe"
    inputs_cfg = cfg.get("inputs", {}) if isinstance(cfg.get("inputs", {}), dict) else {}
    actions_cfg = cfg.get("actions", {}) if isinstance(cfg.get("actions", {}), dict) else {}

    now_ms = _now_ms()
    names = inputs_cfg.get("files", None)
    if not isinstance(names, list) or not names:
        names = ["executor_events.jsonl", "risk_events.jsonl", "alerts.jsonl", "live_pnl_snapshot.jsonl"]
    warn_mb = _to_int(inputs_cfg.get("warn_mb", 300), 300)
    fail_mb = _to_int(inputs_cfg.get("fail_mb", 800), 800)

    files = []
    over_warn = 0
    over_fail = 0
    for name in names:
        n = str(name or "").strip()
        if not n:
            continue
        p = out_root / n
        if not p.exists():
            files.append({"name": n, "present": False, "size_mb": 0.0, "path": p.as_posix()})
            continue
        try:
            size = int(p.stat().st_size)
            mb = float(size) / 1024.0 / 1024.0
        except Exception:
            mb = 0.0
        files.append({"name": n, "present": True, "size_mb": round(mb, 2), "path": p.as_posix()})
        if mb >= float(fail_mb):
            over_fail += 1
        if mb >= float(warn_mb):
            over_warn += 1

    reasons: list[str] = []
    warnings: list[str] = []
    status = "PASS"
    if over_fail > 0:
        reasons.append(f"jsonl_over_fail_mb={int(over_fail)} cap={int(fail_mb)}")
        status = "FAIL"
    elif over_warn > 0:
        warnings.append(f"jsonl_over_warn_mb={int(over_warn)} cap={int(warn_mb)}")
        status = "WARN"

    if mode == "observe" and status == "FAIL":
        status = "WARN"
        warnings = [*warnings, *reasons]
        reasons = ["observe_mode_downgraded_fail_to_warn"]

    suggested_actions: list[dict] = []
    if mode != "observe":
        warn_action = str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
        if status in {"WARN", "FAIL"}:
            suggested_actions.append({"action": warn_action, "reason": "jsonl_budget_exceeded"})

    return {
        "schema": "jsonl_budget_report_v1",
        "ts_ms": int(now_ms),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "mode": mode,
        "status": status,
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "thresholds": {"warn_mb": int(warn_mb), "fail_mb": int(fail_mb)},
        "files": files,
        "ok": status in {"PASS", "WARN"},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/jsonl_budget_policy.json")
    ap.add_argument("--write-report", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    out_root = Path(out_dir).resolve()
    if bool(args.write_report):
        _write_json(out_root / "jsonl_budget_report.json", rep)
    if bool(args.write_md):
        (out_root / "jsonl_budget_summary.md").write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps({"ok": bool(rep.get("ok", False)), "status": rep.get("status"), "reasons": (rep.get("reasons") or [])[:8]}, ensure_ascii=False))
    if str(rep.get("mode", "")).strip().lower() == "enforce" and str(rep.get("status", "")).strip().upper() == "FAIL":
        raise SystemExit("jsonl_budget FAIL (enforce)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

