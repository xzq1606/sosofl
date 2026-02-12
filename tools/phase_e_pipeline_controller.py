from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))
from tools.decision_bundle_registry import (
    DECISION_BUNDLE_ACTIONS_VERSION,
    DECISION_BUNDLE_SCHEMA_VERSION,
    DECISION_BUNDLE_SIGNALS_VERSION,
    SIGNAL_DEFAULT_CAP_AGE_SEC,
    merge_actions,
)


def _now_ms() -> int:
    return int(time.time() * 1000)


def _new_run_id(prefix: str) -> str:
    p = str(prefix or "run").strip() or "run"
    seed = f"{p}:{_now_ms()}:{int(os.getpid())}".encode("utf-8") + os.urandom(8)
    h = hashlib.sha1(seed).hexdigest()[:14]
    return f"{p}_{h}"


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict:
    for _ in range(3):
        try:
            obj = json.loads(_read_text(path))
            return obj if isinstance(obj, dict) else {}
        except Exception:
            time.sleep(0.05)
    return {}


def _champion_strategy_overrides(out_root: Path) -> dict:
    p = out_root / "champion_strategy_override.json"
    obj = _read_json(p) if p.exists() else {}
    if not isinstance(obj, dict) or not obj:
        return {}
    if obj.get("enabled", None) is False:
        return {}
    out: dict = {}
    for k in ["whitelist_csv", "screening_cfg", "base_alpha_cfg", "plan_publish_alpha_cfg"]:
        v = str(obj.get(k, "") or "").strip()
        if v:
            out[k] = v
    try:
        mp = obj.get("max_positions", None)
        if mp is not None and int(mp) > 0:
            out["max_positions"] = int(mp)
    except Exception:
        pass
    if out:
        out["_ref"] = p.as_posix()
        out["_fingerprint"] = str(obj.get("fingerprint", "") or "").strip() or None
        out["_source"] = str(obj.get("source", "") or "").strip() or None
    return out


def _tail_lines(path: Path, max_lines: int) -> list[str]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return []
    return lines[-max_lines:] if len(lines) > max_lines else lines


def _tail_jsonl(path: Path, max_lines: int) -> list[dict]:
    rows: list[dict] = []
    for ln in _tail_lines(path, max_lines=max_lines):
        s = (ln or "").strip()
        if not s:
            continue
        if s.startswith("\ufeff"):
            s = s.lstrip("\ufeff")
        try:
            obj = json.loads(s)
        except Exception:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def _latest_jsonl_obj(path: Path, max_lines: int) -> dict:
    rows = _tail_jsonl(path, max_lines=max_lines)
    last = None
    last_ts = 0
    for r in rows:
        ts = 0
        try:
            ts = int(r.get("ts_ms", 0) or 0)
        except Exception:
            ts = 0
        if ts >= last_ts:
            last_ts = ts
            last = r
    return last if isinstance(last, dict) else {}


def _only_reduce_seen_in_window(out_root: Path, window_hours: int) -> bool:
    start_ms = _now_ms() - int(max(1, int(window_hours))) * 3600 * 1000
    rows = _tail_jsonl(out_root / "risk_events.jsonl", max_lines=2000)
    for r in rows:
        if not isinstance(r, dict):
            continue
        ts = 0
        try:
            ts = int(r.get("ts_ms", 0) or 0)
        except Exception:
            ts = 0
        if ts <= 0 or ts < int(start_ms):
            continue
        if str(r.get("new_mode", "")).upper() == "ONLY_REDUCE":
            return True
    return False


def _only_reduce_last_event(out_root: Path, window_hours: int, *, max_lines: int = 4000) -> dict:
    path = out_root / "risk_events.jsonl"
    rows = _tail_jsonl(path, max_lines=max_lines)
    now_ms = _now_ms()
    window_ms = int(max(1, int(window_hours))) * 3600 * 1000
    start_ms = now_ms - window_ms
    last_any = None
    last_any_ts = 0
    last_in_window = None
    last_in_window_ts = 0
    for r in rows:
        if not isinstance(r, dict):
            continue
        ts = 0
        try:
            ts = int(r.get("ts_ms", 0) or 0)
        except Exception:
            ts = 0
        if ts <= 0:
            continue
        if str(r.get("new_mode", "")).upper() != "ONLY_REDUCE":
            continue
        if ts >= last_any_ts:
            last_any_ts = ts
            last_any = r
        if ts >= int(start_ms) and ts >= last_in_window_ts:
            last_in_window_ts = ts
            last_in_window = r
    out = {"present": bool(path.exists()), "window_hours": int(window_hours)}
    if isinstance(last_any, dict) and last_any_ts > 0:
        out["last_ts_ms"] = last_any_ts
        out["last_reason"] = str(last_any.get("reason", "") or "").strip()[:200]
        out["age_sec"] = int(max(0, (now_ms - last_any_ts) // 1000))
    if isinstance(last_in_window, dict) and last_in_window_ts > 0:
        out["triggered_in_window"] = True
        out["trigger_ts_ms"] = last_in_window_ts
        out["trigger_reason"] = str(last_in_window.get("reason", "") or "").strip()[:200]
    else:
        out["triggered_in_window"] = False
    return out


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _sha256_hex_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _resolve_cfg_path(p: str) -> Path:
    s = str(p or "").strip()
    if not s:
        return Path("")
    pp = Path(s)
    if pp.is_absolute():
        return pp
    return (_repo_root() / pp).resolve()


def _manifest_file_hashes(paths: list[str]) -> list[dict]:
    out: list[dict] = []
    for raw in paths:
        p = _resolve_cfg_path(raw)
        if not str(p):
            continue
        if not p.exists() or not p.is_file():
            out.append({"path": p.as_posix(), "present": False})
            continue
        try:
            out.append({"path": p.as_posix(), "present": True, "sha256": _sha256_hex_file(p), "size": int(p.stat().st_size)})
        except Exception:
            out.append({"path": p.as_posix(), "present": True, "sha256": "error"})
    return out


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _env_bool(name: str, default: bool = False) -> bool:
    v = str(os.environ.get(name, "") or "").strip()
    if not v:
        return bool(default)
    up = v.upper()
    if up in {"1", "TRUE", "YES", "Y", "ON"}:
        return True
    if up in {"0", "FALSE", "NO", "N", "OFF"}:
        return False
    return bool(default)


def _auto_upgrade_disabled() -> bool:
    return _env_bool("PHASEE_DISABLE_AUTO_APPLY_UPGRADE", False)


def _run_module_main(module_name: str, argv: list[str]) -> int:
    old = list(sys.argv)
    try:
        sys.argv = argv
        mod = __import__(module_name, fromlist=["main"])
        fn = getattr(mod, "main", None)
        if not callable(fn):
            raise SystemExit(f"missing main() in {module_name}")
        try:
            return int(fn() or 0)
        except SystemExit as e:
            code = getattr(e, "code", 2)
            if code is None:
                return 0
            try:
                return int(code)
            except Exception:
                return 2
    finally:
        sys.argv = old


def _set_ops_pause(out_root: Path, pause_entries: bool, reason: str = "") -> None:
    p = out_root / "ops_state.json"
    obj = _read_json(p) if p.exists() else {}
    obj = obj if isinstance(obj, dict) else {}
    prev = str(obj.get("reason", "") or "").strip()
    obj["pause_entries"] = bool(pause_entries)
    obj["ts_ms"] = _now_ms()
    r = str(reason or "").strip()
    if pause_entries:
        if r:
            obj["reason"] = r
        else:
            obj.pop("reason", None)
    else:
        if prev:
            obj["last_reason"] = prev
        obj.pop("reason", None)
        if r:
            obj["last_reason"] = r
    _write_json(p, obj)


def _append_alert(out_root: Path, obj: dict) -> None:
    _append_jsonl(out_root / "alerts.jsonl", obj)


def _policy_bool(d: dict, key: str, default: bool = False) -> bool:
    try:
        return bool(d.get(key, default))
    except Exception:
        return bool(default)


def _policy_int(d: dict, key: str, default: int) -> int:
    try:
        return int(d.get(key, default))
    except Exception:
        return int(default)

def _deep_merge(base: dict, override: dict) -> dict:
    if not isinstance(base, dict):
        base = {}
    if not isinstance(override, dict) or not override:
        return dict(base)
    out: dict = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out.get(k, {}), v)
        else:
            out[k] = v
    return out


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _risk_policy_max_positions_count(risk_policy_path: str) -> int | None:
    p = str(risk_policy_path or "").strip()
    if not p:
        return None
    full = Path(p)
    if not full.is_absolute():
        full = _repo_root() / p
    rp = _read_json(full) if full.exists() else {}
    limits = rp.get("limits", {}) if isinstance(rp.get("limits", {}), dict) else {}
    try:
        v = int(limits.get("max_positions_count"))
    except Exception:
        return None
    return int(v) if v > 0 else None


def _latest_production_gate_report(out_root: Path) -> dict | None:
    state = _read_json(out_root / "acceptance_state.json") or {}
    run_id = str(state.get("current_run_id", "") or "").strip()
    if run_id:
        rep = _read_json(out_root / "acceptance_runs" / run_id / "production_gate_report.json")
        if isinstance(rep, dict) and rep:
            rep["_run_id"] = run_id
            return rep
    base = out_root / "acceptance_runs"
    if not base.exists() or not base.is_dir():
        return None
    runs = sorted([p for p in base.iterdir() if p.is_dir()], key=lambda x: x.name, reverse=True)
    for r in runs[:40]:
        rep = _read_json(r / "production_gate_report.json")
        if isinstance(rep, dict) and rep:
            rep["_run_id"] = r.name
            return rep
    return None


def _consecutive_production_gate_ok(out_root: Path, profile: str, *, max_age_sec: int) -> dict:
    base = out_root / "acceptance_runs"
    prof = str(profile or "").strip()
    out = {
        "profile": prof or None,
        "required_consecutive": None,
        "max_age_sec": int(max_age_sec),
        "consecutive_ok": 0,
        "oldest_ts_ms": None,
        "newest_ts_ms": None,
        "oldest_run_id": None,
        "newest_run_id": None,
        "scanned": 0,
    }
    if not prof or not base.exists() or not base.is_dir():
        return out
    now_ms = _now_ms()
    runs = sorted([p for p in base.iterdir() if p.is_dir()], key=lambda x: x.name, reverse=True)
    for r in runs[:400]:
        rep = _read_json(r / "production_gate_report.json")
        out["scanned"] += 1
        if not isinstance(rep, dict) or not rep:
            break
        ts_ms = int(rep.get("ts_ms", 0) or 0)
        if ts_ms <= 0:
            break
        age_sec = int((now_ms - ts_ms) / 1000)
        if age_sec > int(max_age_sec):
            break
        if str(rep.get("profile", "") or "").strip() != prof:
            break
        if not bool(rep.get("ok", False)):
            break
        out["consecutive_ok"] = int(out["consecutive_ok"]) + 1
        if out["newest_ts_ms"] is None:
            out["newest_ts_ms"] = ts_ms
            out["newest_run_id"] = r.name
        out["oldest_ts_ms"] = ts_ms
        out["oldest_run_id"] = r.name
    return out


def _latest_daily_summary(out_root: Path) -> dict | None:
    base = out_root / "daily_reports"
    if not base.exists() or not base.is_dir():
        return None
    items = sorted([p for p in base.glob("daily_summary_*.json") if p.is_file()], key=lambda x: x.name, reverse=True)
    for p in items[:60]:
        d = _read_json(p)
        if isinstance(d, dict) and d:
            d["_path"] = p.as_posix()
            return d
    return None


def _refs_if_exists(out_root: Path, refs: dict) -> dict:
    out: dict = {}
    for k, rel in (refs or {}).items():
        key = str(k or "").strip()
        rp = str(rel or "").strip()
        if not key or not rp:
            continue
        p = out_root / rp
        if p.exists():
            out[key] = p.as_posix()
    return out


def _phase4_observe_refs(out_root: Path) -> dict:
    return _refs_if_exists(
        out_root,
        {
            "shadow_cc_latest": "shadow_cc_latest.json",
            "risk_budget_report": "risk_budget_report.json",
            "risk_budget_summary": "risk_budget_summary.md",
            "position_risk_report": "position_risk_report.json",
            "position_risk_summary": "position_risk_summary.md",
            "concentration_budget_report": "concentration_budget_report.json",
            "concentration_budget_summary": "concentration_budget_summary.md",
            "concentration_budget_after_sizing_report": "concentration_budget_after_sizing_report.json",
            "concentration_budget_after_sizing_summary": "concentration_budget_after_sizing_summary.md",
            "concentration_sizing_report": "concentration_sizing_report.json",
            "concentration_sizing_summary": "concentration_sizing_summary.md",
        },
    )


def _extract_actions_from_daily_summary(summary: dict) -> tuple[list[str], list[dict]]:
    reasons: list[str] = []
    actions: list[dict] = []
    s = summary if isinstance(summary, dict) else {}

    def b(key: str) -> bool | None:
        if key not in s:
            return None
        try:
            return bool(s.get(key))
        except Exception:
            return None

    gate_ok = b("gate_ok")
    if gate_ok is False:
        reasons.append("daily_gate_no_go")

    a_to_b_ok = b("a_to_b_gate_ok")
    if a_to_b_ok is False:
        reasons.append("a_to_b_gate_no_go")
        actions.append({"action": "CONTINUE_SOAK", "reason": "a_to_b_gate_ok=false", "ref": s.get("a_to_b_gate_report")})
        actions.append({"action": "DO_NOT_UPGRADE", "reason": "a_to_b_gate_ok=false"})

    phase_e_upgrade_ok = b("phase_e_upgrade_gate_ok")
    if phase_e_upgrade_ok is False:
        reasons.append("phase_e_upgrade_gate_no_go")
        summ = s.get("phase_e_upgrade_gate_summary") if isinstance(s.get("phase_e_upgrade_gate_summary"), dict) else {}
        top = summ.get("reasons_top", []) if isinstance(summ.get("reasons_top", []), list) else []
        actions.append(
            {
                "action": "HOLD_UPGRADE",
                "reason": "phase_e_upgrade_gate_ok=false",
                "detail": [str(x) for x in top[:6]],
                "ref": s.get("phase_e_upgrade_gate_report"),
            }
        )

    exec_quality_ok = b("exec_quality_ok")
    if exec_quality_ok is False:
        reasons.append("exec_quality_no_go")
        actions.append({"action": "IMPROVE_EXECUTION_QUALITY", "reason": "exec_quality_ok=false", "ref": s.get("m5_exec_quality_report")})

    production_gate_ok = b("production_gate_ok")
    if production_gate_ok is False:
        reasons.append("production_gate_no_go")
        actions.append({"action": "INVESTIGATE_PRODUCTION_GATE", "reason": "production_gate_ok=false"})

    apply_plan_ok = b("apply_plan_ok")
    if apply_plan_ok is False:
        reasons.append("apply_plan_no_go")
        actions.append({"action": "FIX_EXECUTION_PLAN", "reason": "apply_plan_ok=false"})

    return reasons, actions

def _pipeline_stage(out_root: Path, policy: dict) -> str:
    st = _read_json(out_root / "pipeline_state.json")
    s = str((st or {}).get("stage", "") or "").strip().upper()
    try:
        od = str(out_root.as_posix() or "").lower()
        secrets_file = str(os.environ.get("BINANCE_SECRETS_FILE", "") or "").strip().lower()
        infer_testnet = (
            _env_bool("BINANCE_TESTNET", False)
            or ("/phase_e_current" in od)
            or secrets_file.endswith("/binance.json")
            or secrets_file.endswith("\\binance.json")
        )
        if infer_testnet:
            stages_cfg = (policy or {}).get("stages", {})
            if isinstance(stages_cfg, dict) and "TESTNET" in {str(k or "").strip().upper() for k in stages_cfg.keys()}:
                return "TESTNET"
    except Exception:
        pass
    if s:
        return s
    return str((policy or {}).get("default_stage", "LIVE") or "LIVE").strip().upper()


def _extract_applied_steps(steps: list[dict]) -> dict:
    out = {"pause_entries": False, "auto_rollback": False, "auto_upgrade": False}
    for s in steps:
        if not isinstance(s, dict):
            continue
        step = str(s.get("step", "") or "")
        if step == "pause_entries":
            out["pause_entries"] = bool(s.get("applied", False))
        elif step == "auto_rollback":
            out["auto_rollback"] = bool(s.get("applied", False))
        elif step == "auto_upgrade":
            out["auto_upgrade"] = bool(s.get("applied", False))
    return out


def build_decision_bundle(pipeline_report: dict) -> dict:
    rep = pipeline_report if isinstance(pipeline_report, dict) else {}
    ts_ms = int(rep.get("ts_ms", 0) or 0)
    ok = bool(rep.get("ok", False))
    freeze = bool(rep.get("freeze_change", False))
    reasons = rep.get("reasons", []) if isinstance(rep.get("reasons", []), list) else []
    steps = rep.get("steps", []) if isinstance(rep.get("steps", []), list) else []
    applied = _extract_applied_steps(steps)
    out_root = None
    try:
        out_dir = str(rep.get("output_dir", "") or "").strip()
        if out_dir:
            out_root = Path(out_dir)
    except Exception:
        out_root = None
    recon_signal = None
    health_signal = None
    only_reduce_signal = None
    exec_plan_signal = None
    exec_quality_signal = None
    cost_deviation_signal = None
    error_budget_signal = None
    for s in steps:
        if not isinstance(s, dict):
            continue
        if str(s.get("step", "") or "") != "hard_gate_reconciliation":
            continue
        recon_signal = {
            "ok": (bool(s.get("ok")) if s.get("ok", None) is not None else None),
            "severity": (str(s.get("severity", "") or "").strip().upper() or None),
            "category": (
                str((s.get("class") or {}).get("category", "") or "").strip().upper()
                if isinstance(s.get("class", {}), dict)
                else None
            )
            or None,
            "hint": (str((s.get("class") or {}).get("hint", "") or "").strip() if isinstance(s.get("class", {}), dict) else None),
            "last_ts_ms": (int(s.get("last_ts_ms")) if s.get("last_ts_ms", None) is not None else None),
            "counts": (s.get("counts") if isinstance(s.get("counts", None), dict) else None),
            "diffs": (s.get("diffs") if isinstance(s.get("diffs", None), list) else None),
            "blockers": (s.get("blockers") if isinstance(s.get("blockers", None), list) else None),
        }
        break
    for s in steps:
        if not isinstance(s, dict):
            continue
        if str(s.get("step", "") or "") != "precheck_health_fresh":
            continue
        cls = s.get("class", {}) if isinstance(s.get("class", {}), dict) else {}
        health_signal = {
            "ok": (bool(s.get("ok")) if s.get("ok", None) is not None else None),
            "category": (str(cls.get("category", "") or "").strip().upper() or None),
            "hint": (str(cls.get("hint", "") or "").strip() or None),
            "last_ts_ms": (int(s.get("health_ts_ms")) if s.get("health_ts_ms", None) is not None else None),
            "pause_entries": (bool(s.get("pause_entries", False)) if s.get("pause_entries", None) is not None else None),
            "age_sec": (int(s.get("age_sec")) if s.get("age_sec", None) is not None else None),
            "cap_age_sec": (int(s.get("cap_age_sec")) if s.get("cap_age_sec", None) is not None else None),
            "blockers": (s.get("blockers") if isinstance(s.get("blockers", None), list) else None),
        }
        break
    for s in steps:
        if not isinstance(s, dict):
            continue
        if str(s.get("step", "") or "") != "hard_gate_only_reduce":
            continue
        cls = s.get("class", {}) if isinstance(s.get("class", {}), dict) else {}
        only_reduce_signal = {
            "ok": (bool(s.get("ok")) if s.get("ok", None) is not None else None),
            "category": (str(cls.get("category", "") or "").strip().upper() or None),
            "hint": (str(cls.get("hint", "") or "").strip() or None),
            "last_ts_ms": (int(s.get("last_ts_ms")) if s.get("last_ts_ms", None) is not None else None),
            "trigger_ts_ms": (int(s.get("trigger_ts_ms")) if s.get("trigger_ts_ms", None) is not None else None),
            "window_hours": (int(s.get("window_hours")) if s.get("window_hours", None) is not None else None),
            "blockers": (s.get("blockers") if isinstance(s.get("blockers", None), list) else None),
        }
        break
    for s in steps:
        if not isinstance(s, dict):
            continue
        if str(s.get("step", "") or "") != "precheck_execute_plan_confirmed":
            continue
        cls = s.get("class", {}) if isinstance(s.get("class", {}), dict) else {}
        exec_plan_signal = {
            "ok": (bool(s.get("ok")) if s.get("ok", None) is not None else None),
            "category": (str(cls.get("category", "") or "").strip().upper() or None),
            "hint": (str(cls.get("hint", "") or "").strip() or None),
            "dry_run": (bool(s.get("dry_run")) if s.get("dry_run", None) is not None else None),
            "last_ts_ms": (int(s.get("exec_ts_ms")) if s.get("exec_ts_ms", None) is not None else None),
            "age_sec": (int(s.get("age_sec")) if s.get("age_sec", None) is not None else None),
            "cap_age_sec": (int(s.get("cap_age_sec")) if s.get("cap_age_sec", None) is not None else None),
            "dry_run_file_present": (bool(s.get("dry_run_file_present")) if s.get("dry_run_file_present", None) is not None else None),
            "dry_run_ts_ms": (int(s.get("dry_run_ts_ms")) if s.get("dry_run_ts_ms", None) is not None else None),
            "dry_run_age_sec": (int(s.get("dry_run_age_sec")) if s.get("dry_run_age_sec", None) is not None else None),
            "dry_run_newer": (bool(s.get("dry_run_newer")) if s.get("dry_run_newer", None) is not None else None),
            "blockers": (s.get("blockers") if isinstance(s.get("blockers", None), list) else None),
        }
        break

    execq = rep.get("exec_quality_redline_gate", {}) if isinstance(rep.get("exec_quality_redline_gate", {}), dict) else {}
    execq_rep = execq.get("report") if isinstance(execq.get("report", None), dict) else None
    if isinstance(execq_rep, dict) and execq_rep:
        failed = execq_rep.get("failed", []) if isinstance(execq_rep.get("failed", []), list) else []
        ok_rep = bool(execq_rep.get("ok", False))
        cap_age = int(execq.get("cap_age_sec")) if execq.get("cap_age_sec", None) is not None else int(SIGNAL_DEFAULT_CAP_AGE_SEC.get("exec_quality") or 36 * 3600)
        ts_rep = int(execq_rep.get("ts_ms", 0) or 0)
        age_sec = int(((_now_ms() - ts_rep) / 1000.0)) if ts_rep > 0 else None
        cat = "OK" if ok_rep else ("LOW_SAMPLE" if "execq_missing_days" in [str(x) for x in failed] else "REGRESSION")
        hint = "exec_quality_redline ok" if cat == "OK" else ("exec_quality insufficient_data" if cat == "LOW_SAMPLE" else "exec_quality regression")
        exec_quality_signal = {
            "ok": bool(ok_rep),
            "category": cat,
            "hint": hint,
            "last_ts_ms": (int(ts_rep) if ts_rep > 0 else None),
            "age_sec": age_sec,
            "cap_age_sec": cap_age,
            "counts": {"days": ((execq_rep.get("stats", {}) or {}).get("days") if isinstance(execq_rep.get("stats", {}), dict) else None)},
            "blockers": [str(x) for x in failed[:12]],
        }
    else:
        exec_quality_signal = None

    costg = rep.get("cost_deviation_redline_gate", {}) if isinstance(rep.get("cost_deviation_redline_gate", {}), dict) else {}
    cost_rep = costg.get("report") if isinstance(costg.get("report", None), dict) else None
    if isinstance(cost_rep, dict) and cost_rep:
        failed = cost_rep.get("failed", []) if isinstance(cost_rep.get("failed", []), list) else []
        ok_rep = bool(cost_rep.get("ok", False))
        cap_age = int(costg.get("cap_age_sec")) if costg.get("cap_age_sec", None) is not None else int(SIGNAL_DEFAULT_CAP_AGE_SEC.get("cost_deviation") or 36 * 3600)
        ts_rep = int(cost_rep.get("ts_ms", 0) or 0)
        age_sec = int(((_now_ms() - ts_rep) / 1000.0)) if ts_rep > 0 else None
        cat = "OK" if ok_rep else ("LOW_SAMPLE" if "cost_deviation_missing_days" in [str(x) for x in failed] else "REGRESSION")
        hint = "cost_deviation_redline ok" if cat == "OK" else ("cost_deviation insufficient_data" if cat == "LOW_SAMPLE" else "cost_deviation regression")
        cost_deviation_signal = {
            "ok": bool(ok_rep),
            "category": cat,
            "hint": hint,
            "last_ts_ms": (int(ts_rep) if ts_rep > 0 else None),
            "age_sec": age_sec,
            "cap_age_sec": cap_age,
            "counts": {"days": ((cost_rep.get("stats", {}) or {}).get("days") if isinstance(cost_rep.get("stats", {}), dict) else None)},
            "blockers": [str(x) for x in failed[:12]],
        }
    else:
        cost_deviation_signal = None

    pg = rep.get("profitability_gate", {}) if isinstance(rep.get("profitability_gate", {}), dict) else {}
    p_rep = pg.get("report") if isinstance(pg.get("report", None), dict) else None
    if isinstance(p_rep, dict) and p_rep:
        ok_rep = p_rep.get("ok", None)
        ok_rep = bool(ok_rep) if isinstance(ok_rep, bool) else bool(p_rep.get("ok", False))
        ts_rep = int(p_rep.get("ts_ms", 0) or 0)
        age_sec = int(((_now_ms() - ts_rep) / 1000.0)) if ts_rep > 0 else None
        cap_age = int(SIGNAL_DEFAULT_CAP_AGE_SEC.get("profitability") or 36 * 3600)
        reasons0 = p_rep.get("reasons", []) if isinstance(p_rep.get("reasons", []), list) else []
        if bool(ok_rep):
            cat = "OK"
            hint = "m14_profitability ok"
        else:
            low_sample_keys = {"days_covered=", "missing_or_empty_daily_csv", "missing_attribution_coverage_for_latest_date"}
            funding_keys = {"funding_sum_usdt=", "missing_funding_sum", "missing_income_events"}
            if any(any(str(r).startswith(k) for k in low_sample_keys) for r in reasons0):
                cat = "LOW_SAMPLE"
                hint = "m14_profitability insufficient_data"
            elif any(any(str(r).startswith(k) for k in funding_keys) or ("funding" in str(r).lower()) for r in reasons0):
                cat = "FUNDING_RISK"
                hint = "m14_profitability funding_risk"
            else:
                cat = "REGRESSION"
                hint = "m14_profitability regression"
        error_band = None
        net_minus_band = None
        pob = p_rep.get("profit_over_error_band", None)
        if isinstance(pob, dict):
            error_band = pob.get("error_band_usdt", None)
            try:
                if error_band is not None:
                    error_band = float(error_band)
            except Exception:
                error_band = None
            try:
                if error_band is not None:
                    net_minus_band = float(p_rep.get("sum_net_income", 0.0) or 0.0) - float(error_band)
            except Exception:
                net_minus_band = None
        profitability_signal = {
            "ok": bool(ok_rep),
            "category": cat,
            "hint": hint,
            "last_ts_ms": (int(ts_rep) if ts_rep > 0 else None),
            "age_sec": age_sec,
            "cap_age_sec": cap_age,
            "stats": {
                "window_days": (p_rep.get("window_days") if p_rep.get("window_days", None) is not None else None),
                "days_covered": (p_rep.get("days_covered") if p_rep.get("days_covered", None) is not None else None),
                "sum_net_income": (p_rep.get("sum_net_income") if p_rep.get("sum_net_income", None) is not None else None),
                "max_drawdown_abs": (p_rep.get("max_drawdown_abs") if p_rep.get("max_drawdown_abs", None) is not None else None),
                "funding_sum_usdt": (((p_rep.get("income", {}) or {}).get("funding_sum_usdt")) if isinstance(p_rep.get("income", {}), dict) else None),
                "fees_sum_usdt": (((p_rep.get("income", {}) or {}).get("fees_sum_usdt")) if isinstance(p_rep.get("income", {}), dict) else None),
                "error_band_usdt": error_band,
                "net_minus_error_band_usdt": net_minus_band,
            },
            "blockers": [str(x) for x in reasons0[:12]],
        }
        try:
            if isinstance(out_root, Path):
                cd = _read_json(out_root / "cost_deviation_report.json")
                if isinstance(cd, dict):
                    obs = cd.get("observed", {}) if isinstance(cd.get("observed", {}), dict) else {}
                    inp = cd.get("inputs", {}) if isinstance(cd.get("inputs", {}), dict) else {}
                    slip_bps = obs.get("adverse_slippage_bps_mean", None)
                    notional = inp.get("trade_notional_usdt", None)
                    slip_cost = None
                    net_after_slip = None
                    try:
                        if slip_bps is not None and notional is not None:
                            slip_bps_f = float(slip_bps)
                            notional_f = float(notional)
                            if notional_f > 0:
                                slip_cost = float(notional_f) * max(0.0, float(slip_bps_f)) / 10000.0
                    except Exception:
                        slip_cost = None
                    try:
                        sni = (profitability_signal.get("stats", {}) or {}).get("sum_net_income", None)
                        if slip_cost is not None and sni is not None:
                            net_after_slip = float(sni) - float(slip_cost)
                    except Exception:
                        net_after_slip = None
                    profitability_signal["stats"]["trade_notional_usdt"] = notional
                    profitability_signal["stats"]["adverse_slippage_bps_mean"] = slip_bps
                    profitability_signal["stats"]["slippage_cost_usdt"] = slip_cost
                    profitability_signal["stats"]["net_after_slippage_usdt"] = net_after_slip

                attr = _read_json(out_root / "daily_attribution.json")
                if isinstance(attr, dict):
                    cov = attr.get("coverage", {}) if isinstance(attr.get("coverage", {}), dict) else {}
                    profitability_signal["stats"]["attribution_abs_income_symbol_ratio"] = cov.get("abs_income_symbol_ratio", None)
                try:
                    st = profitability_signal.get("stats", {}) if isinstance(profitability_signal.get("stats", {}), dict) else {}
                    funding = st.get("funding_sum_usdt", None)
                    fees = st.get("fees_sum_usdt", None)
                    slip_cost = st.get("slippage_cost_usdt", None)
                    comps = []
                    if funding is not None:
                        comps.append(("FUNDING", abs(float(funding))))
                    if fees is not None:
                        comps.append(("FEES", abs(float(fees))))
                    if slip_cost is not None:
                        comps.append(("SLIPPAGE", abs(float(slip_cost))))
                    if comps:
                        dom = max(comps, key=lambda x: float(x[1]))
                        st["dominant_cost_driver"] = dom[0]
                        st["dominant_cost_usdt"] = float(dom[1])
                        profitability_signal["stats"] = st
                except Exception:
                    pass
        except Exception:
            pass
    else:
        profitability_signal = None

    pf = rep.get("pump_fade_gate", {}) if isinstance(rep.get("pump_fade_gate", {}), dict) else {}
    pf_rep = pf.get("report") if isinstance(pf.get("report", None), dict) else None
    if isinstance(pf_rep, dict) and pf_rep:
        ts_rep = int(pf_rep.get("ts_ms", 0) or 0)
        age_sec = int(((_now_ms() - ts_rep) / 1000.0)) if ts_rep > 0 else None
        cap_age = int(SIGNAL_DEFAULT_CAP_AGE_SEC.get("squeeze_risk") or 6 * 3600)
        tier = str(pf_rep.get("tier", "") or "").upper()
        ok_rep = bool(pf_rep.get("ok", False))
        reasons0 = pf_rep.get("reasons", []) if isinstance(pf_rep.get("reasons", []), list) else []
        if ok_rep and tier == "GO":
            cat = "OK"
            hint = "squeeze_risk low"
        elif ok_rep and tier == "CAUTION":
            cat = "CAUTION"
            hint = "squeeze_risk caution"
        else:
            cat = "HIGH_RISK"
            hint = "squeeze_risk high"
        squeeze_risk_signal = {
            "ok": bool(ok_rep),
            "category": cat,
            "hint": hint,
            "last_ts_ms": (int(ts_rep) if ts_rep > 0 else None),
            "age_sec": age_sec,
            "cap_age_sec": cap_age,
            "blockers": [str(x) for x in reasons0[:12]],
        }
    else:
        squeeze_risk_signal = None

    tr = rep.get("tail_risk_gate", {}) if isinstance(rep.get("tail_risk_gate", {}), dict) else {}
    tr_rep = tr.get("report") if isinstance(tr.get("report", None), dict) else None
    if isinstance(tr_rep, dict) and tr_rep:
        ts_rep = int(tr_rep.get("ts_ms", 0) or 0)
        age_sec = int(((_now_ms() - ts_rep) / 1000.0)) if ts_rep > 0 else None
        cap_age = int(SIGNAL_DEFAULT_CAP_AGE_SEC.get("tail_risk") or 6 * 3600)
        tier = str(tr_rep.get("tier", "") or "").upper()
        ok_rep = bool(tr_rep.get("ok", False))
        reasons0 = tr_rep.get("reasons", []) if isinstance(tr_rep.get("reasons", []), list) else []
        stats0 = tr_rep.get("stats", {}) if isinstance(tr_rep.get("stats", {}), dict) else {}
        days_covered = stats0.get("days_covered", None)
        try:
            days_covered = int(days_covered) if days_covered is not None else None
        except Exception:
            days_covered = None
        if days_covered == 0:
            ok_sig = None
            cat = "MISSING"
            hint = "tail_risk missing_data"
        elif ok_rep and tier == "GO":
            ok_sig = bool(ok_rep)
            cat = "OK"
            hint = "tail_risk low"
        elif ok_rep and tier == "CAUTION":
            ok_sig = bool(ok_rep)
            cat = "CAUTION"
            hint = "tail_risk caution"
        else:
            ok_sig = bool(ok_rep)
            cat = "HIGH_RISK"
            hint = "tail_risk high"
        tail_risk_signal = {
            "ok": ok_sig,
            "category": cat,
            "hint": hint,
            "last_ts_ms": (int(ts_rep) if ts_rep > 0 else None),
            "age_sec": age_sec,
            "cap_age_sec": cap_age,
            "stats": {
                "days_covered": stats0.get("days_covered"),
                "sum_net_income": stats0.get("sum_net_income"),
                "max_drawdown_abs": stats0.get("max_drawdown_abs"),
                "max_drawdown_pct_of_max_notional": stats0.get("max_drawdown_pct_of_max_notional"),
                "worst_day_net_income": stats0.get("worst_day_net_income"),
                "max_consecutive_loss_days": stats0.get("max_consecutive_loss_days"),
                "latest_date": stats0.get("latest_date"),
            },
            "blockers": [str(x) for x in reasons0[:12]],
        }
    else:
        tail_risk_signal = None

    sh = rep.get("shadow_cc_gate", {}) if isinstance(rep.get("shadow_cc_gate", {}), dict) else {}
    sh_rep = sh.get("report") if isinstance(sh.get("report", None), dict) else None
    if isinstance(sh_rep, dict) and sh_rep:
        ts_rep = int(sh_rep.get("ts_ms", 0) or 0)
        age_sec = int(((_now_ms() - ts_rep) / 1000.0)) if ts_rep > 0 else None
        cap_age = int(SIGNAL_DEFAULT_CAP_AGE_SEC.get("shadow_cc") or 6 * 3600)
        tier = str(sh_rep.get("tier", "") or "").upper()
        ok_rep = sh_rep.get("ok", None)
        ok_sig = bool(ok_rep) if isinstance(ok_rep, bool) else None
        reasons0 = sh_rep.get("reasons", []) if isinstance(sh_rep.get("reasons", []), list) else []
        if ok_sig is None:
            cat = "MISSING"
            hint = "shadow_cc missing_or_stale"
        elif ok_sig and tier == "GO":
            cat = "OK"
            hint = "shadow_cc aligned"
        elif ok_sig and tier == "CAUTION":
            cat = "CAUTION"
            hint = "shadow_cc caution"
        else:
            cat = "DIVERGENCE"
            hint = "shadow_cc divergence"
        shadow_cc_signal = {
            "ok": ok_sig,
            "category": cat,
            "hint": hint,
            "last_ts_ms": (int(ts_rep) if ts_rep > 0 else None),
            "age_sec": age_sec,
            "cap_age_sec": cap_age,
            "stats": (sh_rep.get("metrics") if isinstance(sh_rep.get("metrics", {}), dict) else {}),
            "blockers": [str(x) for x in reasons0[:12]],
        }
    else:
        shadow_cc_signal = None

    rs_gate = rep.get("research_guardrails_gate", {}) if isinstance(rep.get("research_guardrails_gate", {}), dict) else {}
    rs_rep = rs_gate.get("stat_report") if isinstance(rs_gate.get("stat_report", None), dict) else None
    if isinstance(rs_rep, dict) and rs_rep:
        ts_rep = int(rs_rep.get("ts_ms", 0) or 0)
        age_sec = int(((_now_ms() - ts_rep) / 1000.0)) if ts_rep > 0 else None
        cap_age = int(SIGNAL_DEFAULT_CAP_AGE_SEC.get("research_stat") or 36 * 3600)
        st = str(rs_rep.get("status", "") or "").strip().upper()
        if st == "PASS":
            cat = "OK"
        elif st == "WARN":
            cat = "WARN"
        elif st == "FAIL":
            cat = "FAIL"
        else:
            cat = "UNKNOWN"
        m = rs_rep.get("metrics", {}) if isinstance(rs_rep.get("metrics", {}), dict) else {}
        research_stat_signal = {
            "ok": bool(rs_rep.get("ok", False)),
            "category": cat,
            "hint": f"research_stat {st.lower()}" if st else "research_stat",
            "last_ts_ms": (int(ts_rep) if ts_rep > 0 else None),
            "age_sec": age_sec,
            "cap_age_sec": cap_age,
            "stats": {
                "psr_prob": m.get("psr_prob"),
                "dsr_prob": m.get("dsr_prob"),
                "pbo": m.get("pbo"),
                "n_trials": m.get("n_trials"),
                "n_obs_est": m.get("n_obs_est"),
            },
            "blockers": [str(x) for x in (rs_rep.get("reasons", []) or [])[:12]] if isinstance(rs_rep.get("reasons", []), list) else [],
        }
    else:
        research_stat_signal = None

    cap_gate = rep.get("capacity_sensitivity_gate", {}) if isinstance(rep.get("capacity_sensitivity_gate", {}), dict) else {}
    cap_rep = cap_gate.get("report") if isinstance(cap_gate.get("report", None), dict) else None
    if isinstance(cap_rep, dict) and cap_rep:
        ts_rep = int(cap_rep.get("ts_ms", 0) or 0)
        age_sec = int(((_now_ms() - ts_rep) / 1000.0)) if ts_rep > 0 else None
        cap_age = int(SIGNAL_DEFAULT_CAP_AGE_SEC.get("capacity") or 36 * 3600)
        st = str(cap_rep.get("status", "") or "").strip().upper()
        if st == "PASS":
            cat = "OK"
        elif st == "WARN":
            cat = "WARN"
        elif st == "FAIL":
            cat = "FAIL"
        else:
            cat = "UNKNOWN"
        worst = cap_rep.get("worst_case", {}) if isinstance(cap_rep.get("worst_case", {}), dict) else {}
        cap_stats = {
            "predicted_cost_floor_bps": worst.get("predicted_floor_bps"),
            "predicted_size_mult": worst.get("predicted_size_mult"),
            "target_notional": worst.get("target_notional"),
            "scale_mult": worst.get("scale_mult"),
        }
        cap_signal = {
            "ok": bool(cap_rep.get("ok", False)),
            "category": cat,
            "hint": f"capacity {st.lower()}" if st else "capacity",
            "last_ts_ms": (int(ts_rep) if ts_rep > 0 else None),
            "age_sec": age_sec,
            "cap_age_sec": cap_age,
            "stats": cap_stats,
            "blockers": [str(x) for x in (cap_rep.get("reasons", []) or [])[:12]] if isinstance(cap_rep.get("reasons", []), list) else [],
        }
    else:
        cap_signal = None

    eb_ts_ms = None
    eb_age = None
    for s in steps:
        if not isinstance(s, dict):
            continue
        if str(s.get("step", "") or "") != "error_budget":
            continue
        eb_ts_ms = int(s.get("report_ts_ms")) if s.get("report_ts_ms", None) is not None else None
        eb_age = int(s.get("age_sec")) if s.get("age_sec", None) is not None else None
        break
    if eb_ts_ms is None:
        eb_cat = "FREEZE" if freeze else "MISSING"
        eb_ok = (not bool(freeze)) if freeze else None
        eb_hint = "freeze_change=true" if freeze else "missing_error_budget_report"
        eb_blockers = (["freeze_change=true"] if freeze else ["missing_error_budget_report"])
    else:
        eb_cat = "FREEZE" if freeze else "OK"
        eb_ok = (not bool(freeze))
        eb_hint = ("freeze_change=true" if freeze else "")
        eb_blockers = (["freeze_change=true"] if freeze else [])
    error_budget_signal = {
        "ok": eb_ok,
        "category": eb_cat,
        "hint": eb_hint,
        "last_ts_ms": eb_ts_ms,
        "age_sec": eb_age,
        "cap_age_sec": int(SIGNAL_DEFAULT_CAP_AGE_SEC.get("error_budget") or 3600),
        "blockers": eb_blockers,
    }
    cg = rep.get("continuity_gate", {}) if isinstance(rep.get("continuity_gate", {}), dict) else {}
    c_rep = cg.get("report") if isinstance(cg.get("report", None), dict) else None
    c_cfg = cg.get("cfg") if isinstance(cg.get("cfg", None), dict) else {}
    if isinstance(c_rep, dict) and c_rep:
        codes = []
        for i in (c_rep.get("issues") or []):
            if isinstance(i, dict) and str(i.get("code", "") or "").strip():
                codes.append(str(i.get("code")).strip())
        cap_sec = None
        try:
            cap_sec = int(((c_rep.get("checks") or {}).get("income") or {}).get("stale_cap_sec"))
        except Exception:
            cap_sec = None
        if "income_cursor_missing" in set(codes):
            cat = "MISSING_INCOME"
            ok_sig = False
            hint = "income cursor missing"
        elif "income_cursor_stale" in set(codes):
            cat = "STALE_INCOME"
            ok_sig = False
            hint = "income cursor stale"
        elif codes:
            cat = "WARN"
            ok_sig = True
            hint = "continuity warn"
        else:
            cat = "OK"
            ok_sig = True
            hint = "continuity ok"
        continuity_signal = {
            "ok": ok_sig,
            "category": cat,
            "hint": hint,
            "last_ts_ms": (int(c_rep.get("ts_ms", 0) or 0) or None),
            "cap_age_sec": (int(cap_sec) if cap_sec is not None else None),
            "blockers": codes[:12],
            "cfg": {"income_stale_cap_sec": (c_cfg.get("income_stale_cap_sec") if isinstance(c_cfg, dict) else None)},
        }
    else:
        continuity_signal = None
    if freeze:
        decision = "FREEZE"
    elif ok:
        decision = "GO"
    else:
        decision = "NO_GO"
    action = "CONTINUE" if decision in {"GO", "FREEZE"} else ("HOLD" if applied.get("pause_entries") else "BLOCK")
    return {
        "schema": "phase_e_decision_bundle_v1",
        "schema_version": int(DECISION_BUNDLE_SCHEMA_VERSION),
        "signals_version": int(DECISION_BUNDLE_SIGNALS_VERSION),
        "actions_version": int(DECISION_BUNDLE_ACTIONS_VERSION),
        "ts_ms": ts_ms or _now_ms(),
        "output_dir": rep.get("output_dir"),
        "producer": rep.get("producer"),
        "cfg_evidence": rep.get("cfg_evidence"),
        "stage": rep.get("stage"),
        "decision": decision,
        "action": action,
        "ok": ok,
        "freeze_change": freeze,
        "reasons": reasons,
        "applied": applied,
        "signals": {
            "reconciliation": recon_signal,
            "health": health_signal,
            "only_reduce": only_reduce_signal,
            "execute_plan": exec_plan_signal,
            "exec_quality": exec_quality_signal,
            "cost_deviation": cost_deviation_signal,
            "error_budget": error_budget_signal,
            "continuity": continuity_signal,
            "profitability": profitability_signal,
            "squeeze_risk": squeeze_risk_signal,
            "tail_risk": tail_risk_signal,
            "shadow_cc": shadow_cc_signal,
            "research_stat": research_stat_signal,
            "capacity": cap_signal,
        },
        "suggested_actions": rep.get("suggested_actions", []) if isinstance(rep.get("suggested_actions", []), list) else [],
        "refs": rep.get("refs", {}) if isinstance(rep.get("refs", {}), dict) else {},
        "daily_gate_latest": rep.get("daily_gate_latest"),
        "production_gate_last": rep.get("production_gate_last"),
        "sequential": rep.get("sequential"),
        "capital_readiness": rep.get("capital_readiness"),
    }


def build_decision_summary(bundle: dict) -> dict:
    b = bundle if isinstance(bundle, dict) else {}
    decision = str(b.get("decision", "") or "").strip().upper()
    action = str(b.get("action", "") or "").strip().upper()
    reasons = b.get("reasons", []) if isinstance(b.get("reasons", []), list) else []
    suggested = b.get("suggested_actions", []) if isinstance(b.get("suggested_actions", []), list) else []
    refs = b.get("refs", {}) if isinstance(b.get("refs", {}), dict) else {}

    why = [str(x or "").strip() for x in reasons if str(x or "").strip()][:12]
    next_actions: list[str] = []
    for a in suggested[:12]:
        if isinstance(a, str):
            s = a.strip()
            if s:
                next_actions.append(s)
        elif isinstance(a, dict):
            s = str(a.get("action", "") or "").strip()
            r = str(a.get("reason", "") or "").strip()
            if s and r:
                next_actions.append(f"{s} ({r})")
            elif s:
                next_actions.append(s)

    headline = f"{decision}:{action}" if decision and action else (decision or action or "UNKNOWN")
    important_refs = []
    for k in [
        "production_gate_report",
        "daily_summary",
        "error_budget_report",
        "reconciliation_report",
        "capital_readiness_report",
        "exec_quality_redline_report",
        "cost_deviation_redline_report",
        "effective_cost_floor_report",
        "research_guardrails_report",
        "risk_budget_report",
        "position_risk_report",
        "concentration_budget_report",
        "concentration_budget_after_sizing_report",
        "concentration_sizing_report",
        "pump_fade_gate_report",
        "m14_profitability_report",
        "m14_calibration_report",
        "m14_calibration_evidence",
    ]:
        v = str(refs.get(k, "") or "").strip()
        if v and v != "None":
            important_refs.append({"name": k, "path": v})

    return {
        "schema": "phase_e_decision_summary_v1",
        "ts_ms": int(b.get("ts_ms", 0) or 0) or _now_ms(),
        "output_dir": b.get("output_dir"),
        "stage": b.get("stage"),
        "decision": decision or None,
        "action": action or None,
        "headline": headline,
        "why": why,
        "next_actions": next_actions,
        "refs": important_refs,
    }


def _write_m14_calibration_artifacts(out_root: Path, m14_cfg_path: str) -> dict:
    try:
        from tools.m14_calibration_report import build_report as build_m14_calibration_report
        from tools.m14_calibration_report import _render_md as render_m14_calibration_md
    except Exception:
        return {}

    cfg = _read_json(Path(str(m14_cfg_path)).resolve()) if str(m14_cfg_path or "").strip() else {}
    window_days = _policy_int(cfg, "window_days", 7)
    min_days_covered = _policy_int(cfg, "min_days_covered", 3)
    suggest_enable_explainability = str(os.environ.get("M14_CALIBRATION_SUGGEST_EXPLAINABILITY", "") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "y",
        "on",
    }

    rep = build_m14_calibration_report(
        out_root,
        window_days=int(window_days),
        min_days_covered=int(min_days_covered),
        suggest_enable_explainability=bool(suggest_enable_explainability),
    )
    p_json = out_root / "m14_calibration_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "m14_calibration_evidence.md"
    p_md.write_text(render_m14_calibration_md(rep), encoding="utf-8")
    return {"m14_calibration_report": p_json.as_posix(), "m14_calibration_evidence": p_md.as_posix()}


def _write_effective_cost_floor_artifacts(out_root: Path, *, cost_redline_cfg: str, execq_redline_cfg: str) -> dict:
    try:
        from tools.effective_cost_floor_report import build_report as build_effective_cost_floor_report
        from tools.effective_cost_floor_report import _render_md as render_effective_cost_floor_md
    except Exception:
        return {}

    rep = build_effective_cost_floor_report(str(out_root), cost_redline_cfg=str(cost_redline_cfg), execq_redline_cfg=str(execq_redline_cfg))
    p_json = out_root / "effective_cost_floor_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "effective_cost_floor_summary.md"
    p_md.write_text(render_effective_cost_floor_md(rep), encoding="utf-8")
    return {"effective_cost_floor_report": p_json.as_posix(), "effective_cost_floor_summary": p_md.as_posix(), "suggested_actions": rep.get("suggested_actions")}


def _write_research_guardrails_artifacts(out_root: Path, cfg_path: str) -> dict:
    try:
        from tools.research_guardrails_report import build_report as build_research_guardrails_report
        from tools.research_guardrails_report import _render_md as render_research_guardrails_md
    except Exception:
        return {}
    rep = build_research_guardrails_report(str(out_root), str(cfg_path))
    p_json = out_root / "research_guardrails_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "research_guardrails_summary.md"
    p_md.write_text(render_research_guardrails_md(rep), encoding="utf-8")
    stat_rep = {}
    p2: Path | None = None
    try:
        from tools.research_stat_gate_report import build_report as build_research_stat_gate_report

        stat_rep = build_research_stat_gate_report(str(out_root))
        p2 = out_root / "research_stat_gate_report.json"
        _write_json(p2, stat_rep)
    except Exception:
        stat_rep = {}
    actions: list[dict] = []
    if isinstance(rep.get("suggested_actions", []), list):
        actions += [a for a in (rep.get("suggested_actions") or []) if isinstance(a, dict)]
    if isinstance(stat_rep.get("suggested_actions", []), list):
        actions += [a for a in (stat_rep.get("suggested_actions") or []) if isinstance(a, dict)]
    return {
        "research_guardrails_report": p_json.as_posix(),
        "research_guardrails_summary": p_md.as_posix(),
        "research_stat_gate_report": (p2.as_posix() if isinstance(p2, Path) else None),
        "suggested_actions": actions,
        "report": rep,
        "stat_report": stat_rep,
    }


def _ensure_strategy_screening_report(
    out_root: Path,
    *,
    screening_cfg: str,
    whitelist_csv: str,
    max_age_sec: int,
) -> dict:
    p = out_root / "strategy_screening_report.json"
    now_ms = _now_ms()
    present = bool(p.exists())
    age_sec = None
    if present:
        try:
            obj = _read_json(p)
            ts = int(obj.get("ts_ms", 0) or 0)
            if ts > 0:
                age_sec = int(max(0.0, float(now_ms - ts) / 1000.0))
        except Exception:
            age_sec = None
    stale = (age_sec is not None) and int(max_age_sec) > 0 and int(age_sec) > int(max_age_sec)
    if present and not stale:
        return {"present": True, "ran": False, "stale": False, "age_sec": age_sec, "path": p.as_posix()}
    argv = [
        "tools/strategy_screening_report.py",
        "--output-dir",
        str(out_root),
        "--cfg",
        str(screening_cfg),
        "--whitelist-csv",
        str(whitelist_csv),
    ]
    exit_code = _run_module_main("tools.strategy_screening_report", argv)
    ok_after = bool(p.exists())
    return {
        "present": bool(present),
        "ran": True,
        "stale": bool(stale),
        "exit_code": int(exit_code),
        "ok_after": bool(ok_after),
        "path": p.as_posix(),
        "cfg": str(screening_cfg),
        "whitelist_csv": str(whitelist_csv),
    }


def _write_data_quality_artifacts(out_root: Path, cfg_path: str) -> dict:
    try:
        from tools.data_quality_report import build_report as build_data_quality_report
        from tools.data_quality_report import _render_md as render_data_quality_md
    except Exception:
        return {}
    rep = build_data_quality_report(str(out_root), str(cfg_path))
    p_json = out_root / "data_quality_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "data_quality_summary.md"
    p_md.write_text(render_data_quality_md(rep), encoding="utf-8")
    return {"data_quality_report": p_json.as_posix(), "data_quality_summary": p_md.as_posix(), "suggested_actions": rep.get("suggested_actions"), "report": rep}


def _write_squeeze_risk_artifacts(out_root: Path, cfg_path: str) -> dict:
    try:
        from tools.squeeze_risk_report import build_report as build_squeeze_risk_report
        from tools.squeeze_risk_report import _render_md as render_squeeze_risk_md
    except Exception:
        return {}
    rep = build_squeeze_risk_report(str(out_root), str(cfg_path))
    p_json = out_root / "squeeze_risk_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "squeeze_risk_summary.md"
    p_md.write_text(render_squeeze_risk_md(rep), encoding="utf-8")
    return {"squeeze_risk_report": p_json.as_posix(), "squeeze_risk_summary": p_md.as_posix(), "suggested_actions": rep.get("suggested_actions"), "report": rep}


def _write_funding_risk_artifacts(out_root: Path, cfg_path: str) -> dict:
    try:
        from tools.funding_risk_report import build_report as build_funding_risk_report
        from tools.funding_risk_report import _render_md as render_funding_risk_md
    except Exception:
        return {}
    rep = build_funding_risk_report(str(out_root), str(cfg_path))
    p_json = out_root / "funding_risk_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "funding_risk_summary.md"
    p_md.write_text(render_funding_risk_md(rep), encoding="utf-8")
    return {"funding_risk_report": p_json.as_posix(), "funding_risk_summary": p_md.as_posix(), "suggested_actions": rep.get("suggested_actions"), "report": rep}


def _write_liquidity_gate_artifacts(out_root: Path, cfg_path: str) -> dict:
    try:
        from tools.liquidity_gate_report import build_report as build_liquidity_gate_report
        from tools.liquidity_gate_report import _render_md as render_liquidity_gate_md
    except Exception:
        return {}
    rep = build_liquidity_gate_report(str(out_root), str(cfg_path))
    p_json = out_root / "liquidity_gate_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "liquidity_gate_summary.md"
    p_md.write_text(render_liquidity_gate_md(rep), encoding="utf-8")
    return {"liquidity_gate_report": p_json.as_posix(), "liquidity_gate_summary": p_md.as_posix(), "suggested_actions": rep.get("suggested_actions"), "report": rep}


def _write_jsonl_budget_artifacts(out_root: Path, cfg_path: str) -> dict:
    try:
        from tools.jsonl_budget_report import build_report as build_jsonl_budget_report
        from tools.jsonl_budget_report import _render_md as render_jsonl_budget_md
    except Exception:
        return {}
    rep = build_jsonl_budget_report(str(out_root), str(cfg_path))
    p_json = out_root / "jsonl_budget_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "jsonl_budget_summary.md"
    p_md.write_text(render_jsonl_budget_md(rep), encoding="utf-8")
    return {"jsonl_budget_report": p_json.as_posix(), "jsonl_budget_summary": p_md.as_posix(), "suggested_actions": rep.get("suggested_actions"), "report": rep}


def _write_risk_budget_artifacts(out_root: Path, cfg_path: str) -> dict:
    try:
        from tools.risk_budget_report import build_report as build_risk_budget_report
        from tools.risk_budget_report import _render_md as render_risk_budget_md
    except Exception:
        return {}
    rep = build_risk_budget_report(str(out_root), str(cfg_path))
    p_json = out_root / "risk_budget_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "risk_budget_summary.md"
    p_md.write_text(render_risk_budget_md(rep), encoding="utf-8")
    return {"risk_budget_report": p_json.as_posix(), "risk_budget_summary": p_md.as_posix(), "suggested_actions": rep.get("suggested_actions"), "report": rep}


def _write_capacity_sensitivity_artifacts(out_root: Path, cfg_path: str) -> dict:
    try:
        from tools.capacity_sensitivity_report import build_report as build_capacity_sensitivity_report
        from tools.capacity_sensitivity_report import _render_md as render_capacity_sensitivity_md
    except Exception:
        return {}
    rep = build_capacity_sensitivity_report(str(out_root), str(cfg_path))
    p_json = out_root / "capacity_sensitivity_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "capacity_sensitivity_summary.md"
    p_md.write_text(render_capacity_sensitivity_md(rep), encoding="utf-8")
    return {"capacity_sensitivity_report": p_json.as_posix(), "capacity_sensitivity_summary": p_md.as_posix(), "suggested_actions": rep.get("suggested_actions"), "report": rep}


def _write_position_risk_artifacts(out_root: Path, cfg_path: str) -> dict:
    try:
        from tools.position_risk_report import build_report as build_position_risk_report
        from tools.position_risk_report import _render_md as render_position_risk_md
    except Exception:
        return {}
    rep = build_position_risk_report(str(out_root), str(cfg_path))
    p_json = out_root / "position_risk_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "position_risk_summary.md"
    p_md.write_text(render_position_risk_md(rep), encoding="utf-8")
    return {"position_risk_report": p_json.as_posix(), "position_risk_summary": p_md.as_posix(), "suggested_actions": rep.get("suggested_actions"), "report": rep}


def _write_concentration_budget_artifacts(
    out_root: Path,
    cfg_path: str,
    *,
    plan_path_override: str | None = None,
    report_name: str = "concentration_budget_report.json",
    summary_name: str = "concentration_budget_summary.md",
) -> dict:
    try:
        from tools.concentration_budget_report import build_report as build_concentration_budget_report
        from tools.concentration_budget_report import _render_md as render_concentration_budget_md
    except Exception:
        return {}
    rep = build_concentration_budget_report(str(out_root), str(cfg_path), plan_path_override=plan_path_override)
    p_json = out_root / str(report_name)
    _write_json(p_json, rep)
    p_md = out_root / str(summary_name)
    p_md.write_text(render_concentration_budget_md(rep), encoding="utf-8")
    key_report = str(Path(str(report_name)).stem)
    key_summary = str(Path(str(summary_name)).stem)
    return {key_report: p_json.as_posix(), key_summary: p_md.as_posix(), "suggested_actions": rep.get("suggested_actions"), "report": rep}


def _write_plan_feasibility_artifacts(out_root: Path, cfg_path: str, *, plan_path_override: str | None = None) -> dict:
    try:
        from tools.plan_feasibility_report import build_report as build_plan_feasibility_report
        from tools.plan_feasibility_report import _render_md as render_plan_feasibility_md
    except Exception:
        return {}
    rep = build_plan_feasibility_report(str(out_root), str(cfg_path), plan_path_override=plan_path_override)
    p_json = out_root / "plan_feasibility_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "plan_feasibility_summary.md"
    p_md.write_text(render_plan_feasibility_md(rep), encoding="utf-8")
    return {"plan_feasibility_report": p_json.as_posix(), "plan_feasibility_summary": p_md.as_posix(), "suggested_actions": rep.get("suggested_actions"), "report": rep}


def _write_concentration_sizing_artifacts(out_root: Path, cfg_path: str, *, apply: bool) -> dict:
    try:
        from tools.concentration_plan_sizer import _render_md as render_concentration_sizing_md
        from tools.concentration_plan_sizer import build_report as build_concentration_sizing_report
    except Exception:
        return {}
    rep = build_concentration_sizing_report(str(out_root), str(cfg_path), apply=bool(apply))
    p_json = out_root / "concentration_sizing_report.json"
    _write_json(p_json, rep)
    p_md = out_root / "concentration_sizing_summary.md"
    p_md.write_text(render_concentration_sizing_md(rep), encoding="utf-8")
    return {
        "concentration_sizing_report": p_json.as_posix(),
        "concentration_sizing_summary": p_md.as_posix(),
        "suggested_actions": rep.get("suggested_actions"),
        "report": rep,
    }


def build_pipeline_report(out_root: Path, policy: dict, *, apply: bool, policy_path: str = "") -> dict:
    t0 = _now_ms()
    pipe_run_id = _new_run_id("phasee_pipe")
    steps: list[dict] = []
    reasons: list[str] = []
    continuity_rep: dict | None = None
    continuity_cfg_effective: dict | None = None
    continuity_action = None
    steps.append({"step": "producer", "ts_ms": _now_ms(), "producer_id": "phase_e_pipeline_controller", "run_id": pipe_run_id})

    stage = _pipeline_stage(out_root, policy)
    stages_cfg = policy.get("stages", {}) if isinstance(policy.get("stages", {}), dict) else {}
    stage_override = stages_cfg.get(stage, {}) if isinstance(stages_cfg.get(stage, {}), dict) else {}
    effective_policy = _deep_merge(policy, stage_override)

    pre_cfg = effective_policy.get("precheck", {}) if isinstance(effective_policy.get("precheck", {}), dict) else {}
    refresh_cfg = effective_policy.get("refresh", {}) if isinstance(effective_policy.get("refresh", {}), dict) else {}
    gates_cfg = effective_policy.get("gates", {}) if isinstance(effective_policy.get("gates", {}), dict) else {}
    actions_cfg = effective_policy.get("actions", {}) if isinstance(effective_policy.get("actions", {}), dict) else {}
    promote_cfg = effective_policy.get("promote", {}) if isinstance(effective_policy.get("promote", {}), dict) else {}
    is_testnet = _env_bool("BINANCE_TESTNET", False) or str(stage).strip().upper() == "TESTNET"
    upgrade_cfg = effective_policy.get("upgrade", {}) if isinstance(effective_policy.get("upgrade", {}), dict) else {}
    budgets_cfg = effective_policy.get("budgets", {}) if isinstance(effective_policy.get("budgets", {}), dict) else {}
    freeze_cfg = budgets_cfg.get("freeze", {}) if isinstance(budgets_cfg.get("freeze", {}), dict) else {}

    daily = _latest_daily_summary(out_root)
    daily_actions: list[dict] = []
    if isinstance(daily, dict) and daily:
        _, daily_actions = _extract_actions_from_daily_summary(daily)
    upgrade_blocked_by_daily = any(
        str(a.get("action", "") or "") in {"DO_NOT_UPGRADE", "HOLD_UPGRADE"} for a in daily_actions if isinstance(a, dict)
    )

    eb = _read_json(out_root / "error_budget_report.json")
    freeze = bool(eb.get("freeze_change", False)) if isinstance(eb, dict) else False
    if _policy_bool(freeze_cfg, "ignore_error_budget_freeze", False):
        freeze = False
    suppress_publish_on_freeze = _policy_bool(freeze_cfg, "suppress_publish_on_freeze", True)
    block_upgrade_on_freeze = _policy_bool(freeze_cfg, "block_upgrade_on_freeze", True)
    eb_ts_ms = int(eb.get("ts_ms", 0) or 0) if isinstance(eb, dict) else 0
    eb_age_sec = (float(_now_ms() - eb_ts_ms) / 1000.0) if eb_ts_ms > 0 else None
    steps.append(
        {
            "step": "error_budget",
            "ts_ms": _now_ms(),
            "ok": (not bool(freeze)) if isinstance(eb, dict) else None,
            "freeze_change": bool(freeze) if isinstance(eb, dict) else None,
            "report_ts_ms": (int(eb_ts_ms) if eb_ts_ms > 0 else None),
            "age_sec": (int(eb_age_sec) if eb_age_sec is not None else None),
        }
    )
    eb_action = None
    if freeze:
        eb_action = {
            "action": "FREEZE_CHANGES",
            "reason": "error_budget:FREEZE",
            "detail": [],
            "ref": (out_root / "error_budget_report.json").as_posix(),
        }

    health = _read_json(out_root / "healthcheck.json")
    health_action = None
    if _policy_bool(pre_cfg, "require_health_fresh", True):
        max_age = float(_policy_int(pre_cfg, "max_health_age_sec", 900))
        ts = int(health.get("ts_ms", 0) or 0) if isinstance(health, dict) else 0
        pause_entries = bool(health.get("pause_entries", False)) if isinstance(health, dict) else False
        category = "UNKNOWN"
        hint = ""
        blockers: list[str] = []
        if ts <= 0:
            reasons.append("missing_healthcheck_ts_ms")
            category = "MISSING_TS"
            hint = "healthcheck ts_ms missing"
            blockers.append("missing_ts_ms")
        else:
            age_sec = (float(_now_ms() - ts)) / 1000.0
            if age_sec > float(max_age):
                reasons.append(f"healthcheck_stale age_sec={age_sec:.0f} cap={max_age:.0f}")
                category = "STALE"
                hint = "healthcheck stale"
                blockers.append(f"age_sec={age_sec:.0f} cap={max_age:.0f}")
            elif pause_entries:
                category = "PAUSED"
                hint = "pause_entries=true"
            else:
                category = "OK"
        if category in {"MISSING_TS", "STALE"}:
            health_action = {
                "action": "RESTART_EXECUTOR_LOOP",
                "reason": f"healthcheck_{category.lower()}",
                "detail": blockers[:6],
                "ref": (out_root / "healthcheck.json").as_posix(),
                "priority": 10,
                "guardrails": {"requires_apply": False},
            }
        steps.append({"step": "precheck_health_fresh", "ts_ms": _now_ms(), "health_ts_ms": ts})
        steps[-1]["ok"] = category in {"OK", "PAUSED"}
        steps[-1]["pause_entries"] = pause_entries
        steps[-1]["age_sec"] = (int(max(0, (_now_ms() - ts) // 1000)) if ts > 0 else None)
        steps[-1]["cap_age_sec"] = int(max_age)
        steps[-1]["class"] = {"category": category, "hint": hint}
        steps[-1]["blockers"] = blockers[:12]

    if _policy_bool(pre_cfg, "require_execution_plan_present", True):
        plan = out_root / "execution_plan_latest.txt"
        if not plan.exists():
            reasons.append("missing_execution_plan_latest_txt")
        steps.append({"step": "precheck_plan_present", "ts_ms": _now_ms(), "present": bool(plan.exists())})

    exec_action = None
    exec_res = _read_json(out_root / "execute_plan_result.json")
    exec_dry_path = out_root / "execute_plan_result_dry_run.json"
    exec_dry = _read_json(exec_dry_path) if exec_dry_path.exists() else {}
    exec_ts = int(exec_res.get("ts_ms", 0) or 0) if isinstance(exec_res, dict) else 0
    dry_run = bool(exec_res.get("dry_run", False)) if isinstance(exec_res, dict) and exec_res else None
    dry_ts = int(exec_dry.get("ts_ms", 0) or 0) if isinstance(exec_dry, dict) and exec_dry else 0
    cap_exec_age = int(_policy_int(pre_cfg, "max_execute_plan_age_sec", 3 * 3600))
    age_sec = int(max(0, (_now_ms() - exec_ts) // 1000)) if exec_ts > 0 else None
    dry_age_sec = int(max(0, (_now_ms() - dry_ts) // 1000)) if dry_ts > 0 else None
    dry_newer = bool(dry_ts > 0 and dry_ts > exec_ts)
    exec_category = "UNKNOWN"
    exec_hint = ""
    exec_blockers: list[str] = []
    if not isinstance(exec_res, dict) or not exec_res:
        exec_category = "MISSING"
        exec_hint = "missing_execute_plan_result"
        exec_blockers.append("missing_execute_plan_result")
    elif dry_run is True:
        exec_category = "DRY_RUN"
        exec_hint = "execute_plan_result dry_run=true (possible overwrite)"
        exec_blockers.append("dry_run=true")
    elif exec_ts <= 0:
        exec_category = "TS_MISSING"
        exec_hint = "execute_plan_result ts_ms missing"
        exec_blockers.append("execute_plan_ts_missing")
    elif age_sec is not None and age_sec > int(cap_exec_age):
        exec_category = "TOO_OLD"
        exec_hint = "execute_plan_result too old"
        exec_blockers.append(f"age_sec={age_sec} cap={cap_exec_age}")
    else:
        exec_category = "OK"
        exec_hint = ""

    marker = _read_json(out_root / "phase_e_env_change_marker.json")
    marker_ts = int(marker.get("ts_ms", 0) or 0) if isinstance(marker, dict) else 0
    marker_kind = str(marker.get("kind", "") or "").strip().lower() if isinstance(marker, dict) else ""
    if marker_ts > 0 and exec_ts > 0 and marker_ts > exec_ts:
        exec_blockers.append(f"env_changed_after_last_exec kind={marker_kind} ts_ms={marker_ts}")
        if exec_category == "OK":
            exec_category = "ENV_CHANGED"
            exec_hint = "env changed after last execute_plan; confirm execution"

    if exec_dry_path.exists():
        exec_blockers.append("dry_run_result_present")
        if dry_newer and exec_category in {"MISSING", "TS_MISSING", "DRY_RUN", "TOO_OLD"}:
            exec_blockers.append("dry_run_result_newer_than_exec_result")

    require_exec_confirm = _policy_bool(pre_cfg, "require_execute_plan_confirmed", False)
    if require_exec_confirm:
        if exec_category == "MISSING":
            reasons.append("missing_execute_plan_result")
        elif exec_category == "DRY_RUN":
            reasons.append("execute_plan_dry_run=true")
        elif exec_category == "TS_MISSING":
            reasons.append("execute_plan_ts_missing")
        elif exec_category == "TOO_OLD":
            reasons.append(f"execute_plan_stale_age_sec={age_sec} cap={cap_exec_age}")
        elif exec_category == "ENV_CHANGED":
            reasons.append(f"execute_plan_env_changed_after_last_exec ts_ms={marker_ts}")

    if exec_category in {"MISSING", "TS_MISSING"}:
        exec_action = {
            "action": "FIX_EXECUTION_PLAN_PIPELINE",
            "reason": f"execute_plan:{exec_category}",
            "detail": exec_blockers[:6],
            "ref": (out_root / "execute_plan_result.json").as_posix(),
            "priority": 30,
            "guardrails": {"requires_apply": True},
        }
    elif exec_category in {"DRY_RUN", "TOO_OLD"}:
        exec_action = {
            "action": "CONFIRM_EXECUTION_PLAN",
            "reason": f"execute_plan:{exec_category}",
            "detail": exec_blockers[:6],
            "ref": (out_root / "execute_plan_result.json").as_posix(),
            "priority": 30,
            "guardrails": {"requires_apply": True},
        }
    elif exec_category == "ENV_CHANGED":
        exec_action = {
            "action": "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO",
            "reason": "execute_plan:ENV_CHANGED",
            "detail": exec_blockers[:6],
            "ref": (out_root / "phase_e_env_change_marker.json").as_posix(),
            "priority": 35,
            "guardrails": {"requires_apply": False},
        }

    steps.append(
        {
            "step": "precheck_execute_plan_confirmed",
            "ts_ms": _now_ms(),
            "ok": exec_category == "OK",
            "dry_run": dry_run,
            "exec_ts_ms": exec_ts or None,
            "age_sec": age_sec,
            "cap_age_sec": int(cap_exec_age),
            "dry_run_file_present": bool(exec_dry_path.exists()),
            "dry_run_ts_ms": (dry_ts or None),
            "dry_run_age_sec": dry_age_sec,
            "dry_run_newer": bool(dry_newer),
            "class": {"category": exec_category, "hint": exec_hint},
            "blockers": exec_blockers[:12],
        }
    )

    hard_cfg = effective_policy.get("hard_gates", {}) if isinstance(effective_policy.get("hard_gates", {}), dict) else {}
    recon_action = None
    recon_cfg = hard_cfg.get("reconciliation", {}) if isinstance(hard_cfg.get("reconciliation", {}), dict) else {}
    if _policy_bool(recon_cfg, "enabled", True):
        last = _latest_jsonl_obj(out_root / "reconciliation_report.jsonl", max_lines=800)
        ok = None
        severity = None
        ts = int(last.get("ts_ms", 0) or 0) if isinstance(last, dict) and last else 0
        if isinstance(last, dict) and last:
            ok_raw = last.get("ok", None)
            if ok_raw is not None:
                ok = bool(ok_raw)
            else:
                severity = str(last.get("severity", "") or "").strip().upper() or None
                if severity is not None:
                    ok = severity == "OK"
        diffs = (
            [str(x) for x in (last.get("diffs") or []) if str(x).strip()]
            if isinstance(last, dict) and isinstance(last.get("diffs"), list)
            else []
        )
        counts = last.get("counts") if isinstance(last, dict) and isinstance(last.get("counts"), dict) else None
        probe_kind = str(last.get("probe_kind", "") or "").strip().upper() if isinstance(last, dict) else ""
        category = "UNKNOWN"
        hint = ""
        blockers: list[str] = []
        if not isinstance(last, dict) or not last:
            category = "MISSING"
            hint = "missing_reconciliation_report"
            blockers.append("missing_reconciliation_report")
        elif ok is True:
            category = "OK"
        elif ok is False:
            if any(x in {"open_orders_unreadable", "positions_unreadable"} for x in diffs):
                category = "BINANCE_PRIVATE_PROBE_UNREADABLE"
                hint = "positions/open_orders unreadable; do not upgrade; check BINANCE_PRIVATE_PROBE"
            elif probe_kind and probe_kind != "BINANCE_PRIVATE_PROBE":
                category = f"RECON_PROBE_KIND={probe_kind}"
                hint = "reconciliation signal derived from non-private-probe source; verify"
            else:
                category = "RECON_FAIL"
                hint = "reconciliation reported not ok"
            blockers += diffs[:8]
            if not blockers:
                blockers.append("reconciliation_not_ok")
        else:
            category = "UNKNOWN"
            hint = "reconciliation ok unknown"
        if ok is False:
            reasons.append(f"reconciliation_no_go category={category}")
            recon_ref = (out_root / "reconciliation_report.jsonl").as_posix()
            recon_action = {
                "action": "FIX_RECONCILIATION",
                "reason": f"reconciliation_no_go:{category}",
                "detail": blockers[:6],
                "ref": recon_ref,
            }
        steps.append(
            {
                "step": "hard_gate_reconciliation",
                "ts_ms": _now_ms(),
                "ok": ok,
                "severity": severity,
                "counts": counts,
                "diffs": diffs,
                "class": {"category": category, "hint": hint},
                "blockers": blockers[:12],
                "last_ts_ms": ts or None,
            }
        )

    only_reduce_action = None
    only_reduce_cfg = hard_cfg.get("only_reduce", {}) if isinstance(hard_cfg.get("only_reduce", {}), dict) else {}
    if _policy_bool(only_reduce_cfg, "enabled", True):
        only_reduce_enforce = _policy_bool(only_reduce_cfg, "enforce", True)
        w = _policy_int(only_reduce_cfg, "window_hours", 24)
        last = _only_reduce_last_event(out_root, window_hours=int(w))
        triggered = bool(last.get("triggered_in_window", False))
        present = bool(last.get("present", False))
        category = "UNKNOWN"
        hint = ""
        blockers: list[str] = []
        if not present:
            category = "MISSING"
            hint = "risk_events.jsonl missing"
        elif triggered:
            category = "TRIGGERED_RECENTLY"
            r = str(last.get("trigger_reason", "") or "").strip()
            hint = "ONLY_REDUCE triggered in window"
            if r:
                blockers.append(r)
            ac = only_reduce_cfg.get("auto_clear_dependency", {}) if isinstance(only_reduce_cfg.get("auto_clear_dependency", {}), dict) else {}
            if _policy_bool(ac, "enabled", True) and len(blockers) == 1 and blockers[0].startswith("ops_pause:"):
                dep = blockers[0].split(":", 1)[1].strip()
                allowed = ac.get("reasons", ["api_failed", "connectivity_failed", "time_skew"])
                if isinstance(allowed, list) and dep in {str(x or "").strip() for x in allowed if str(x or "").strip()}:
                    state = _read_json(out_root / "ops_state.json") or {}
                    st_pause = bool(state.get("pause_entries", False)) if isinstance(state, dict) else True
                    st_lr = str((state.get("last_reason", "") if isinstance(state, dict) else "") or "")
                    st_ts = int(state.get("ts_ms", 0) or 0) if isinstance(state, dict) else 0
                    trig_ts = int(last.get("trigger_ts_ms", 0) or 0)
                    if (not st_pause) and st_lr.startswith(f"auto_clear:{dep}") and st_ts > trig_ts:
                        min_age_sec = _policy_int(ac, "min_age_sec", 600)
                        now_ms = _now_ms()
                        ok_age = (now_ms - st_ts) >= int(max(0, int(min_age_sec))) * 1000
                        if ok_age:
                            alerts = _tail_jsonl(out_root / "alerts.jsonl", max_lines=2000)
                            cleared = False
                            for ev in reversed(alerts):
                                if not isinstance(ev, dict):
                                    continue
                                if str(ev.get("kind", "") or "") != "ops_pause_auto_cleared":
                                    continue
                                if str(ev.get("reason", "") or "").strip() != dep:
                                    continue
                                ts2 = int(ev.get("ts_ms", 0) or 0)
                                if ts2 > trig_ts:
                                    cleared = True
                                break
                            if cleared:
                                triggered = False
                                category = "RECOVERED_AUTO_CLEAR"
                                hint = "ONLY_REDUCE recovered after dependency cleared"
                                blockers = []
            if bool(triggered) and (not bool(only_reduce_enforce)):
                category = "TRIGGERED_RECENTLY_SOFT"
                hint = "ONLY_REDUCE triggered but not enforced"
        else:
            age_sec = last.get("age_sec", None)
            if isinstance(age_sec, int) and age_sec >= int(w) * 3600:
                category = "TRIGGERED_STALE"
                hint = "ONLY_REDUCE seen but outside window"
                lr = str(last.get("last_reason", "") or "").strip()
                if lr:
                    blockers.append(lr)
            else:
                category = "OK"
        if bool(triggered) and bool(only_reduce_enforce):
            reasons.append("only_reduce_no_go")
            only_reduce_action = {
                "action": "ENFORCE_ONLY_REDUCE",
                "reason": f"only_reduce:{category}",
                "detail": blockers[:6],
                "ref": (out_root / "risk_events.jsonl").as_posix(),
                "priority": 100,
                "guardrails": {"requires_apply": True},
            }
        steps.append(
            {
                "step": "hard_gate_only_reduce",
                "ts_ms": _now_ms(),
                "ok": ((not bool(triggered)) if bool(only_reduce_enforce) else True) if present else None,
                "last_ts_ms": (last.get("last_ts_ms") if isinstance(last.get("last_ts_ms", None), int) else None),
                "trigger_ts_ms": (last.get("trigger_ts_ms") if isinstance(last.get("trigger_ts_ms", None), int) else None),
                "window_hours": int(w),
                "class": {"category": category, "hint": hint},
                "blockers": blockers[:12],
                "enforce": bool(only_reduce_enforce),
            }
        )

    if _policy_bool(refresh_cfg, "enabled", True):
        rp_path = str(os.environ.get("RISK_POLICY_PATH", "") or "").strip()
        rp_cap = _risk_policy_max_positions_count(rp_path) if rp_path else None
        champ_over = _champion_strategy_overrides(out_root)
        configured_max_positions = _policy_int(refresh_cfg, "max_positions", 10)
        if isinstance(champ_over, dict) and champ_over:
            if champ_over.get("max_positions", None) is not None:
                try:
                    configured_max_positions = int(champ_over.get("max_positions"))
                except Exception:
                    configured_max_positions = configured_max_positions
        effective_max_positions = int(configured_max_positions)
        if rp_cap is not None:
            effective_max_positions = int(min(int(effective_max_positions), int(rp_cap)))
        wl_csv = str((champ_over.get("whitelist_csv") if isinstance(champ_over, dict) else None) or refresh_cfg.get("whitelist_csv", "configs/whitelists/universe_active.csv"))
        screening_cfg = str((champ_over.get("screening_cfg") if isinstance(champ_over, dict) else None) or refresh_cfg.get("screening_cfg", "configs/strategy_screening_policy.json"))
        base_alpha_cfg = str((champ_over.get("base_alpha_cfg") if isinstance(champ_over, dict) else None) or refresh_cfg.get("base_alpha_cfg", "configs/directional_short_perp_plan_gen.json"))
        plan_publish_alpha_cfg = str((champ_over.get("plan_publish_alpha_cfg") if isinstance(champ_over, dict) else None) or refresh_cfg.get("plan_publish_alpha_cfg", "configs/directional_short_perp_plan_gen.json"))
        argv = [
            "tools/phase_e_strategy_refresh.py",
            "--output-dir",
            str(out_root),
            "--whitelist-csv",
            wl_csv,
            "--screening-cfg",
            screening_cfg,
            "--base-alpha-cfg",
            base_alpha_cfg,
            "--plan-publish-alpha-cfg",
            plan_publish_alpha_cfg,
            "--max-positions",
            str(effective_max_positions),
        ]
        publish = _policy_bool(refresh_cfg, "publish", True)
        if freeze and suppress_publish_on_freeze:
            publish = False
        if publish:
            argv.append("--publish")
        _run_module_main("tools.phase_e_strategy_refresh", argv)
        steps.append(
            {
                "step": "strategy_refresh",
                "ts_ms": _now_ms(),
                "publish": bool(publish),
                "freeze_change": bool(freeze),
                "max_positions_configured": int(configured_max_positions),
                "risk_policy_path": rp_path or None,
                "risk_policy_max_positions_count": int(rp_cap) if rp_cap is not None else None,
                "max_positions_effective": int(effective_max_positions),
                "champion_override": (
                    {"ref": champ_over.get("_ref"), "fingerprint": champ_over.get("_fingerprint"), "source": champ_over.get("_source")}
                    if isinstance(champ_over, dict) and champ_over
                    else None
                ),
                "cfgs": {"whitelist_csv": wl_csv, "screening_cfg": screening_cfg, "base_alpha_cfg": base_alpha_cfg, "plan_publish_alpha_cfg": plan_publish_alpha_cfg},
            }
        )

    alpha_gate = gates_cfg.get("alpha_canary", {}) if isinstance(gates_cfg.get("alpha_canary", {}), dict) else {}
    alpha_gate_cfg = str(alpha_gate.get("cfg", "configs/alpha_canary_gate_policy.json"))
    alpha_gate_rep: dict | None = None
    if _policy_bool(alpha_gate, "enabled", True):
        alpha_enforce = _policy_bool(alpha_gate, "enforce", True)
        argv = [
            "tools/alpha_canary_gate.py",
            "--output-dir",
            str(out_root),
            "--cfg",
            alpha_gate_cfg,
        ]
        if _policy_bool(alpha_gate, "write_report", True):
            argv.append("--write-report")
        exit_code = _run_module_main("tools.alpha_canary_gate", argv)
        alpha_gate_rep = _read_json(out_root / "alpha_canary_gate_report.json")
        if (exit_code != 0 or not bool(alpha_gate_rep.get("ok", False))) and bool(alpha_enforce):
            reasons.append("alpha_canary_gate_no_go")
        steps.append({"step": "alpha_canary_gate", "ts_ms": _now_ms(), "exit_code": int(exit_code), "enforce": bool(alpha_enforce)})

    execq_gate = gates_cfg.get("exec_quality_redline", {}) if isinstance(gates_cfg.get("exec_quality_redline", {}), dict) else {}
    execq_gate_cfg = str(execq_gate.get("cfg", "configs/exec_quality_redline_policy_live.json"))
    execq_gate_rep: dict | None = None
    execq_action = None
    execq_entry_action = None
    execq_cap_age = None
    if _policy_bool(execq_gate, "enabled", False):
        execq_enforce = _policy_bool(execq_gate, "enforce", True)
        execq_cap_age = _policy_int(execq_gate, "max_age_sec", SIGNAL_DEFAULT_CAP_AGE_SEC.get("exec_quality") or 36 * 3600)
        argv = ["tools/exec_quality_redline_report.py", "--output-dir", str(out_root), "--cfg", execq_gate_cfg, "--write-report"]
        exit_code = _run_module_main("tools.exec_quality_redline_report", argv)
        execq_gate_rep = _read_json(out_root / "exec_quality_redline_report.json")
        if isinstance(execq_gate_rep, dict) and execq_gate_rep:
            failed = execq_gate_rep.get("failed", []) if isinstance(execq_gate_rep.get("failed", []), list) else []
            if not bool(execq_gate_rep.get("ok", False)):
                cat = "LOW_SAMPLE" if "execq_missing_days" in [str(x) for x in failed] else "REGRESSION"
                execq_action = {
                    "action": "HOLD_UPGRADE",
                    "reason": f"exec_quality:{cat}",
                    "detail": [str(x) for x in failed[:8]],
                    "ref": (out_root / "exec_quality_redline_report.json").as_posix(),
                }
                if cat == "REGRESSION" and (not is_testnet):
                    execq_entry_action = {
                        "action": "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO",
                        "reason": f"exec_quality:{cat}",
                        "detail": [str(x) for x in failed[:8]],
                        "ref": (out_root / "exec_quality_redline_report.json").as_posix(),
                    }
        if execq_enforce and (exit_code != 0 or not bool(execq_gate_rep.get("ok", False))):
            reasons.append("exec_quality_redline_no_go")
        steps.append({"step": "exec_quality_redline", "ts_ms": _now_ms(), "exit_code": int(exit_code), "enforce": bool(execq_enforce)})

    cost_gate = gates_cfg.get("cost_deviation_redline", {}) if isinstance(gates_cfg.get("cost_deviation_redline", {}), dict) else {}
    cost_gate_cfg = str(cost_gate.get("cfg", "configs/cost_deviation_redline_policy_live.json"))
    cost_gate_rep: dict | None = None
    cost_action = None
    cost_entry_action = None
    cost_cap_age = None
    if _policy_bool(cost_gate, "enabled", False):
        cost_enforce = _policy_bool(cost_gate, "enforce", False)
        cost_cap_age = _policy_int(cost_gate, "max_age_sec", SIGNAL_DEFAULT_CAP_AGE_SEC.get("cost_deviation") or 36 * 3600)
        argv = ["tools/cost_deviation_redline_report.py", "--output-dir", str(out_root), "--cfg", cost_gate_cfg, "--write-report"]
        exit_code = _run_module_main("tools.cost_deviation_redline_report", argv)
        cost_gate_rep = _read_json(out_root / "cost_deviation_redline_report.json")
        if isinstance(cost_gate_rep, dict) and cost_gate_rep:
            failed = cost_gate_rep.get("failed", []) if isinstance(cost_gate_rep.get("failed", []), list) else []
            if not bool(cost_gate_rep.get("ok", False)):
                cat = "LOW_SAMPLE" if "cost_deviation_missing_days" in [str(x) for x in failed] else "REGRESSION"
                cost_action = {
                    "action": "HOLD_UPGRADE",
                    "reason": f"cost_deviation:{cat}",
                    "detail": [str(x) for x in failed[:8]],
                    "ref": (out_root / "cost_deviation_redline_report.json").as_posix(),
                }
        if cost_enforce and (exit_code != 0 or not bool(cost_gate_rep.get("ok", False))):
            reasons.append("cost_deviation_redline_no_go")
        steps.append({"step": "cost_deviation_redline", "ts_ms": _now_ms(), "exit_code": int(exit_code), "enforce": bool(cost_enforce)})

    pf_gate = gates_cfg.get("pump_fade", {}) if isinstance(gates_cfg.get("pump_fade", {}), dict) else {}
    pf_gate_cfg = str(pf_gate.get("cfg", "configs/pump_fade_gate_policy.json"))
    pf_gate_rep: dict | None = None
    pf_action = None
    pf_upgrade_action = None
    if _policy_bool(pf_gate, "enabled", False):
        pf_enforce = _policy_bool(pf_gate, "enforce", True)
        argv = ["tools/pump_fade_gate.py", "--output-dir", str(out_root), "--cfg", pf_gate_cfg]
        if _policy_bool(pf_gate, "write_report", True):
            argv.append("--write-report")
        exit_code = _run_module_main("tools.pump_fade_gate", argv)
        pf_gate_rep = _read_json(out_root / "pump_fade_gate_report.json")
        if isinstance(pf_gate_rep, dict) and pf_gate_rep:
            tier = str(pf_gate_rep.get("tier", "") or "").upper()
            ok_rep = bool(pf_gate_rep.get("ok", False))
            reasons0 = pf_gate_rep.get("reasons", []) if isinstance(pf_gate_rep.get("reasons", []), list) else []
            if not ok_rep or tier == "NO_GO":
                pf_action = {
                    "action": "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO",
                    "reason": "squeeze_risk:HIGH_RISK",
                    "detail": [str(x) for x in reasons0[:10]],
                    "ref": (out_root / "pump_fade_gate_report.json").as_posix(),
                }
                pf_upgrade_action = {
                    "action": "DO_NOT_UPGRADE",
                    "reason": "squeeze_risk:HIGH_RISK",
                    "detail": [str(x) for x in reasons0[:10]],
                    "ref": (out_root / "pump_fade_gate_report.json").as_posix(),
                }
            elif tier == "CAUTION":
                pf_action = {
                    "action": "EXTEND_SOAK",
                    "reason": "squeeze_risk:CAUTION",
                    "detail": [str(x) for x in reasons0[:10]],
                    "ref": (out_root / "pump_fade_gate_report.json").as_posix(),
                }
                pf_upgrade_action = {
                    "action": "HOLD_UPGRADE",
                    "reason": "squeeze_risk:CAUTION",
                    "detail": [str(x) for x in reasons0[:10]],
                    "ref": (out_root / "pump_fade_gate_report.json").as_posix(),
                }
        if (exit_code != 0 or not bool((pf_gate_rep or {}).get("ok", False))) and bool(pf_enforce):
            reasons.append("pump_fade_no_go")
        steps.append({"step": "pump_fade_gate", "ts_ms": _now_ms(), "exit_code": int(exit_code), "enforce": bool(pf_enforce)})

    tr_gate = gates_cfg.get("tail_risk", {}) if isinstance(gates_cfg.get("tail_risk", {}), dict) else {}
    tr_gate_cfg = str(tr_gate.get("cfg", "configs/tail_risk_gate_policy.json"))
    tr_gate_rep: dict | None = None
    tr_action = None
    tr_action_enforce_only_reduce = None
    if _policy_bool(tr_gate, "enabled", False):
        tr_enforce = _policy_bool(tr_gate, "enforce", True)
        argv = ["tools/tail_risk_gate.py", "--output-dir", str(out_root), "--cfg", tr_gate_cfg]
        if _policy_bool(tr_gate, "write_report", True):
            argv.append("--write-report")
        exit_code = _run_module_main("tools.tail_risk_gate", argv)
        tr_gate_rep = _read_json(out_root / "tail_risk_gate_report.json")
        if isinstance(tr_gate_rep, dict) and tr_gate_rep:
            tier = str(tr_gate_rep.get("tier", "") or "").upper()
            ok_rep = bool(tr_gate_rep.get("ok", False))
            reasons0 = tr_gate_rep.get("reasons", []) if isinstance(tr_gate_rep.get("reasons", []), list) else []
            if not ok_rep or tier == "NO_GO":
                tr_action = {
                    "action": "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO",
                    "reason": "tail_risk:HIGH_RISK",
                    "detail": [str(x) for x in reasons0[:10]],
                    "ref": (out_root / "tail_risk_gate_report.json").as_posix(),
                }
                tr_action_enforce_only_reduce = {
                    "action": "ENFORCE_ONLY_REDUCE",
                    "reason": "tail_risk:HIGH_RISK",
                    "detail": [str(x) for x in reasons0[:10]],
                    "ref": (out_root / "tail_risk_gate_report.json").as_posix(),
                    "priority": 100,
                    "guardrails": {"requires_apply": True},
                }
            elif tier == "CAUTION":
                tr_action = {
                    "action": "EXTEND_SOAK",
                    "reason": "tail_risk:CAUTION",
                    "detail": [str(x) for x in reasons0[:10]],
                    "ref": (out_root / "tail_risk_gate_report.json").as_posix(),
                }
        if tr_enforce and (exit_code != 0 or not bool((tr_gate_rep or {}).get("ok", False))):
            reasons.append("tail_risk_no_go")
        steps.append({"step": "tail_risk_gate", "ts_ms": _now_ms(), "exit_code": int(exit_code), "enforce": bool(tr_enforce)})
        if apply and isinstance(tr_action_enforce_only_reduce, dict) and tr_action_enforce_only_reduce:
            if not is_testnet:
                _set_ops_pause(out_root, True, reason="tail_risk_high")
                steps.append({"step": "pause_entries", "ts_ms": _now_ms(), "applied": True, "reason": "tail_risk_high"})
            else:
                steps.append({"step": "pause_entries", "ts_ms": _now_ms(), "applied": False, "reason": "tail_risk_high_skipped_testnet"})

    sh_gate = gates_cfg.get("shadow_cc", {}) if isinstance(gates_cfg.get("shadow_cc", {}), dict) else {}
    sh_gate_cfg = str(sh_gate.get("cfg", "configs/shadow_cc_gate_policy.json"))
    sh_gate_rep: dict | None = None
    sh_action = None
    if _policy_bool(sh_gate, "enabled", False):
        sh_enforce = _policy_bool(sh_gate, "enforce", False)
        argv = ["tools/shadow_cc_gate.py", "--output-dir", str(out_root), "--cfg", sh_gate_cfg]
        if _policy_bool(sh_gate, "write_report", True):
            argv.append("--write-report")
        exit_code = _run_module_main("tools.shadow_cc_gate", argv)
        sh_gate_rep = _read_json(out_root / "shadow_cc_gate_report.json")
        if isinstance(sh_gate_rep, dict) and sh_gate_rep:
            tier = str(sh_gate_rep.get("tier", "") or "").upper()
            ok_rep = bool(sh_gate_rep.get("ok", False))
            reasons0 = sh_gate_rep.get("reasons", []) if isinstance(sh_gate_rep.get("reasons", []), list) else []
            if (not ok_rep) or tier == "NO_GO":
                sh_action = {
                    "action": "HOLD_UPGRADE",
                    "reason": "shadow_cc:DIVERGENCE",
                    "detail": [str(x) for x in reasons0[:10]],
                    "ref": (out_root / "shadow_cc_gate_report.json").as_posix(),
                }
            elif tier == "CAUTION":
                sh_action = {
                    "action": "EXTEND_SOAK",
                    "reason": "shadow_cc:CAUTION",
                    "detail": [str(x) for x in reasons0[:10]],
                    "ref": (out_root / "shadow_cc_gate_report.json").as_posix(),
                }
        if sh_enforce and (exit_code != 0 or not bool((sh_gate_rep or {}).get("ok", False))):
            reasons.append("shadow_cc_no_go")
        steps.append({"step": "shadow_cc_gate", "ts_ms": _now_ms(), "exit_code": int(exit_code), "enforce": bool(sh_enforce)})

    profit_gate = gates_cfg.get("profitability", {}) if isinstance(gates_cfg.get("profitability", {}), dict) else {}
    profit_gate_cfg = str(profit_gate.get("cfg", "configs/m14_acceptance.json") or "configs/m14_acceptance.json")
    profit_gate_rep: dict | None = None
    profit_action = None
    profit_driver_actions: list[dict] = []
    if _policy_bool(profit_gate, "enabled", False):
        profit_enforce = _policy_bool(profit_gate, "enforce", False)
        argv = ["tools/m14_profitability_check.py", "--output-dir", str(out_root), "--cfg", profit_gate_cfg]
        exit_code = _run_module_main("tools.m14_profitability_check", argv)
        profit_gate_rep = _read_json(out_root / "m14_profitability_report.json")
        if isinstance(profit_gate_rep, dict) and profit_gate_rep:
            ok_rep = bool(profit_gate_rep.get("ok", True))
            reasons0 = profit_gate_rep.get("reasons", []) if isinstance(profit_gate_rep.get("reasons", []), list) else []
            if not ok_rep:
                low_sample_keys = {
                    "days_covered=",
                    "missing_or_empty_daily_csv",
                    "missing_attribution_coverage_for_latest_date",
                    "cost_report_date_mismatch:",
                }
                funding_keys = {"funding_sum_usdt=", "missing_funding_sum", "missing_income_events"}
                if any(any(str(r).startswith(k) for k in low_sample_keys) for r in reasons0):
                    cat = "LOW_SAMPLE"
                elif any(any(str(r).startswith(k) for k in funding_keys) or ("funding" in str(r).lower()) for r in reasons0):
                    cat = "FUNDING_RISK"
                else:
                    cat = "REGRESSION"
                profit_action = {
                    "action": "HOLD_UPGRADE",
                    "reason": f"profitability:{cat}",
                    "detail": [str(x) for x in reasons0[:10]],
                    "ref": (out_root / "m14_profitability_report.json").as_posix(),
                }
            try:
                cd = _read_json(out_root / "cost_deviation_report.json")
                obs = cd.get("observed", {}) if isinstance((cd or {}).get("observed", {}), dict) else {}
                inp = cd.get("inputs", {}) if isinstance((cd or {}).get("inputs", {}), dict) else {}
                slip_bps = obs.get("adverse_slippage_bps_mean", None)
                notional = inp.get("trade_notional_usdt", None)
                slip_cost = None
                if slip_bps is not None and notional is not None:
                    slip_bps_f = float(slip_bps)
                    notional_f = float(notional)
                    if notional_f > 0:
                        slip_cost = float(notional_f) * max(0.0, float(slip_bps_f)) / 10000.0
                net_income = profit_gate_rep.get("sum_net_income", None)
                if slip_cost is not None and net_income is not None:
                    net_after_slip = float(net_income) - float(slip_cost)
                    if net_after_slip < 0.0:
                        profit_action = {
                            "action": "HOLD_UPGRADE",
                            "reason": "profitability:NET_AFTER_SLIPPAGE_NEG",
                            "detail": [
                                f"sum_net_income={float(net_income):.6f}",
                                f"slippage_cost_usdt={float(slip_cost):.6f}",
                                f"net_after_slippage_usdt={float(net_after_slip):.6f}",
                            ],
                            "ref": (out_root / "cost_deviation_report.json").as_posix(),
                        }
                if isinstance(profit_action, dict):
                    inc = profit_gate_rep.get("income", {}) if isinstance(profit_gate_rep.get("income", {}), dict) else {}
                    funding = inc.get("funding_sum_usdt", None)
                    fees = inc.get("fees_sum_usdt", None)
                    comps = []
                    try:
                        if funding is not None:
                            comps.append(("FUNDING", abs(float(funding))))
                        if fees is not None:
                            comps.append(("FEES", abs(float(fees))))
                        if slip_cost is not None:
                            comps.append(("SLIPPAGE", abs(float(slip_cost))))
                    except Exception:
                        comps = []
                    if comps:
                        dom = max(comps, key=lambda x: float(x[1]))
                        if dom[0] in {"SLIPPAGE", "FEES"}:
                            profit_driver_actions.append(
                                {
                                    "action": "REDUCE_TURNOVER",
                                    "reason": f"profitability_driver:{dom[0]}",
                                    "detail": [f"dominant_cost_usdt={float(dom[1]):.6f}"],
                                    "ref": (out_root / "m14_profitability_report.json").as_posix(),
                                }
                            )
                        elif dom[0] == "FUNDING":
                            profit_driver_actions.append(
                                {
                                    "action": "REDUCE_POSITION_SIZE",
                                    "reason": "profitability_driver:FUNDING",
                                    "detail": [f"dominant_cost_usdt={float(dom[1]):.6f}"],
                                    "ref": (out_root / "m14_profitability_report.json").as_posix(),
                                }
                            )
            except Exception:
                pass
        if profit_enforce and (exit_code != 0 or not bool((profit_gate_rep or {}).get("ok", False))):
            reasons.append("profitability_no_go")
        steps.append({"step": "profitability", "ts_ms": _now_ms(), "exit_code": int(exit_code), "enforce": bool(profit_enforce)})

    m14_calibration_refs: dict = {}
    if _policy_bool(profit_gate, "enabled", False):
        try:
            m14_calibration_refs = _write_m14_calibration_artifacts(out_root, profit_gate_cfg) or {}
        except Exception:
            m14_calibration_refs = {}

    ns_gate = gates_cfg.get("notional_scaler", {}) if isinstance(gates_cfg.get("notional_scaler", {}), dict) else {}
    ns_gate_cfg = str(ns_gate.get("cfg", "configs/notional_scaler_policy.json"))
    ns_gate_rep: dict | None = None
    if _policy_bool(ns_gate, "enabled", True):
        argv = ["tools/notional_scaler_report.py", "--output-dir", str(out_root), "--cfg", ns_gate_cfg, "--write-report"]
        _run_module_main("tools.notional_scaler_report", argv)
        ns_gate_rep = _read_json(out_root / "notional_scaler_report.json")
        steps.append({"step": "notional_scaler", "ts_ms": _now_ms(), "cfg": ns_gate_cfg, "status": (ns_gate_rep or {}).get("status")})

    cost_floor_refs: dict = {}
    try:
        cost_cfg = str((cost_gate.get("cfg", "configs/cost_deviation_redline_policy_live.json") if isinstance(cost_gate, dict) else "configs/cost_deviation_redline_policy_live.json") or "configs/cost_deviation_redline_policy_live.json")
        execq_cfg = str((execq_gate.get("cfg", "configs/exec_quality_redline_policy_live.json") if isinstance(execq_gate, dict) else "configs/exec_quality_redline_policy_live.json") or "configs/exec_quality_redline_policy_live.json")
        cost_floor_refs = _write_effective_cost_floor_artifacts(out_root, cost_redline_cfg=cost_cfg, execq_redline_cfg=execq_cfg) or {}
    except Exception:
        cost_floor_refs = {}

    data_quality_refs: dict = {}
    data_quality_gate = gates_cfg.get("data_quality", {}) if isinstance(gates_cfg.get("data_quality", {}), dict) else {}
    data_quality_cfg = str(data_quality_gate.get("cfg", "configs/data_quality_policy.json") or "configs/data_quality_policy.json")
    if _policy_bool(data_quality_gate, "enabled", False):
        try:
            wl_csv = str(refresh_cfg.get("whitelist_csv", "configs/whitelists/universe_active.csv") or "configs/whitelists/universe_active.csv")
            screening_cfg = str(refresh_cfg.get("screening_cfg", "configs/strategy_screening_policy.json") or "configs/strategy_screening_policy.json")
            ensure = _ensure_strategy_screening_report(out_root, screening_cfg=screening_cfg, whitelist_csv=wl_csv, max_age_sec=36 * 3600)
            steps.append({"step": "ensure_strategy_screening_report", "ts_ms": _now_ms(), **({k: v for k, v in ensure.items() if k in {"ran", "stale", "exit_code", "ok_after", "path"}})})
        except Exception:
            pass
        try:
            data_quality_refs = _write_data_quality_artifacts(out_root, data_quality_cfg) or {}
        except Exception:
            data_quality_refs = {}
        rep = data_quality_refs.get("report") if isinstance(data_quality_refs, dict) else None
        if isinstance(rep, dict):
            mode = str(rep.get("mode", "") or "").strip().lower()
            status = str(rep.get("status", "") or "").strip().upper()
            if mode == "enforce" and status == "FAIL":
                reasons.append("data_quality_no_go")
        steps.append({"step": "data_quality", "ts_ms": _now_ms(), "cfg": data_quality_cfg})

    jsonl_budget_refs: dict = {}
    jsonl_budget_gate = gates_cfg.get("jsonl_budget", {}) if isinstance(gates_cfg.get("jsonl_budget", {}), dict) else {}
    jsonl_budget_cfg = str(jsonl_budget_gate.get("cfg", "configs/jsonl_budget_policy.json") or "configs/jsonl_budget_policy.json")
    if _policy_bool(jsonl_budget_gate, "enabled", False):
        try:
            jsonl_budget_refs = _write_jsonl_budget_artifacts(out_root, jsonl_budget_cfg) or {}
        except Exception:
            jsonl_budget_refs = {}
        rep = jsonl_budget_refs.get("report") if isinstance(jsonl_budget_refs, dict) else None
        if isinstance(rep, dict):
            mode = str(rep.get("mode", "") or "").strip().lower()
            status = str(rep.get("status", "") or "").strip().upper()
            if mode == "enforce" and status == "FAIL":
                reasons.append("jsonl_budget_no_go")
        steps.append({"step": "jsonl_budget", "ts_ms": _now_ms(), "cfg": jsonl_budget_cfg})

    squeeze_risk_refs: dict = {}
    squeeze_gate = gates_cfg.get("squeeze_risk", {}) if isinstance(gates_cfg.get("squeeze_risk", {}), dict) else {}
    squeeze_cfg = str(squeeze_gate.get("cfg", "configs/squeeze_risk_policy.json") or "configs/squeeze_risk_policy.json")
    if _policy_bool(squeeze_gate, "enabled", False):
        try:
            squeeze_risk_refs = _write_squeeze_risk_artifacts(out_root, squeeze_cfg) or {}
        except Exception:
            squeeze_risk_refs = {}
        rep = squeeze_risk_refs.get("report") if isinstance(squeeze_risk_refs, dict) else None
        if isinstance(rep, dict):
            mode = str(rep.get("mode", "") or "").strip().lower()
            status = str(rep.get("status", "") or "").strip().upper()
            if mode == "enforce" and status == "FAIL":
                reasons.append("squeeze_risk_no_go")
        steps.append({"step": "squeeze_risk", "ts_ms": _now_ms(), "cfg": squeeze_cfg})

    funding_risk_refs: dict = {}
    funding_gate = gates_cfg.get("funding_risk", {}) if isinstance(gates_cfg.get("funding_risk", {}), dict) else {}
    funding_cfg = str(funding_gate.get("cfg", "configs/funding_risk_policy.json") or "configs/funding_risk_policy.json")
    if _policy_bool(funding_gate, "enabled", False):
        try:
            funding_risk_refs = _write_funding_risk_artifacts(out_root, funding_cfg) or {}
        except Exception:
            funding_risk_refs = {}
        rep = funding_risk_refs.get("report") if isinstance(funding_risk_refs, dict) else None
        if isinstance(rep, dict):
            mode = str(rep.get("mode", "") or "").strip().lower()
            status = str(rep.get("status", "") or "").strip().upper()
            if mode == "enforce" and status == "FAIL":
                reasons.append("funding_risk_no_go")
        steps.append({"step": "funding_risk", "ts_ms": _now_ms(), "cfg": funding_cfg})

    liquidity_refs: dict = {}
    liquidity_gate = gates_cfg.get("liquidity_gate", {}) if isinstance(gates_cfg.get("liquidity_gate", {}), dict) else {}
    liquidity_cfg = str(liquidity_gate.get("cfg", "configs/liquidity_gate_policy.json") or "configs/liquidity_gate_policy.json")
    if _policy_bool(liquidity_gate, "enabled", False):
        try:
            liquidity_refs = _write_liquidity_gate_artifacts(out_root, liquidity_cfg) or {}
        except Exception:
            liquidity_refs = {}
        rep = liquidity_refs.get("report") if isinstance(liquidity_refs, dict) else None
        if isinstance(rep, dict):
            mode = str(rep.get("mode", "") or "").strip().lower()
            status = str(rep.get("status", "") or "").strip().upper()
            if mode == "enforce" and status == "FAIL":
                reasons.append("liquidity_gate_no_go")
        steps.append({"step": "liquidity_gate", "ts_ms": _now_ms(), "cfg": liquidity_cfg})

    research_guardrails_refs: dict = {}
    research_gate = gates_cfg.get("research_guardrails", {}) if isinstance(gates_cfg.get("research_guardrails", {}), dict) else {}
    research_gate_cfg = str(research_gate.get("cfg", "configs/research_guardrails_policy.json") or "configs/research_guardrails_policy.json")
    if _policy_bool(research_gate, "enabled", False):
        try:
            research_guardrails_refs = _write_research_guardrails_artifacts(out_root, research_gate_cfg) or {}
        except Exception:
            research_guardrails_refs = {}
        rep = research_guardrails_refs.get("report") if isinstance(research_guardrails_refs, dict) else None
        if isinstance(rep, dict):
            mode = str(rep.get("mode", "") or "").strip().lower()
            status = str(rep.get("status", "") or "").strip().upper()
            if mode == "enforce" and status == "FAIL":
                reasons.append("research_guardrails_no_go")
        steps.append({"step": "research_guardrails", "ts_ms": _now_ms(), "cfg": research_gate_cfg})

    concentration_refs: dict = {}
    concentration_after_refs: dict = {}
    concentration_gate = gates_cfg.get("concentration_budget", {}) if isinstance(gates_cfg.get("concentration_budget", {}), dict) else {}
    concentration_cfg = str(concentration_gate.get("cfg", "configs/concentration_budget_policy.json") or "configs/concentration_budget_policy.json")
    if _policy_bool(concentration_gate, "enabled", False):
        try:
            concentration_refs = _write_concentration_budget_artifacts(out_root, concentration_cfg) or {}
        except Exception:
            concentration_refs = {}
        rep = concentration_refs.get("report") if isinstance(concentration_refs, dict) else None
        if isinstance(rep, dict):
            mode = str(rep.get("mode", "") or "").strip().lower()
            status = str(rep.get("status", "") or "").strip().upper()
            if mode == "enforce" and status == "FAIL":
                reasons.append("concentration_budget_no_go")
        steps.append({"step": "concentration_budget", "ts_ms": _now_ms(), "cfg": concentration_cfg})

    plan_feasibility_refs: dict = {}
    plan_feasibility_gate = gates_cfg.get("plan_feasibility", {}) if isinstance(gates_cfg.get("plan_feasibility", {}), dict) else {}
    plan_feasibility_cfg = str(plan_feasibility_gate.get("cfg", "configs/plan_feasibility_policy.json") or "configs/plan_feasibility_policy.json")
    if _policy_bool(plan_feasibility_gate, "enabled", False):
        try:
            plan_feasibility_refs = _write_plan_feasibility_artifacts(out_root, plan_feasibility_cfg) or {}
        except Exception:
            plan_feasibility_refs = {}
        rep = plan_feasibility_refs.get("report") if isinstance(plan_feasibility_refs, dict) else None
        if isinstance(rep, dict):
            mode = str(rep.get("mode", "") or "").strip().lower()
            status = str(rep.get("status", "") or "").strip().upper()
            if mode == "enforce" and status == "FAIL":
                reasons.append("plan_feasibility_no_go")
        steps.append({"step": "plan_feasibility", "ts_ms": _now_ms(), "cfg": plan_feasibility_cfg})

    concentration_sizing_refs: dict = {}
    concentration_sizing_gate = gates_cfg.get("concentration_sizing", {}) if isinstance(gates_cfg.get("concentration_sizing", {}), dict) else {}
    concentration_sizing_cfg = str(
        concentration_sizing_gate.get("cfg", "configs/concentration_sizing_policy.json") or "configs/concentration_sizing_policy.json"
    )
    if _policy_bool(concentration_sizing_gate, "enabled", False):
        try:
            concentration_sizing_refs = _write_concentration_sizing_artifacts(out_root, concentration_sizing_cfg, apply=bool(apply)) or {}
        except Exception:
            concentration_sizing_refs = {}
        rep = concentration_sizing_refs.get("report") if isinstance(concentration_sizing_refs, dict) else None
        if isinstance(rep, dict):
            mode = str(rep.get("mode", "") or "").strip().lower()
            status = str(rep.get("status", "") or "").strip().upper()
            if mode == "enforce" and status == "FAIL":
                reasons.append("concentration_sizing_no_go")
            outs = rep.get("outputs", {}) if isinstance(rep.get("outputs", {}), dict) else {}
            sized_latest = str(outs.get("sized_plan_latest", "") or "").strip()
            if sized_latest:
                try:
                    concentration_after_refs = _write_concentration_budget_artifacts(
                        out_root,
                        concentration_cfg,
                        plan_path_override=sized_latest,
                        report_name="concentration_budget_after_sizing_report.json",
                        summary_name="concentration_budget_after_sizing_summary.md",
                    ) or {}
                except Exception:
                    concentration_after_refs = {}
        steps.append({"step": "concentration_sizing", "ts_ms": _now_ms(), "cfg": concentration_sizing_cfg, "applied": bool(apply)})

    position_risk_refs: dict = {}
    position_risk_gate = gates_cfg.get("position_risk", {}) if isinstance(gates_cfg.get("position_risk", {}), dict) else {}
    position_risk_cfg = str(position_risk_gate.get("cfg", "configs/position_risk_policy.json") or "configs/position_risk_policy.json")
    if _policy_bool(position_risk_gate, "enabled", False):
        try:
            position_risk_refs = _write_position_risk_artifacts(out_root, position_risk_cfg) or {}
        except Exception:
            position_risk_refs = {}
        rep = position_risk_refs.get("report") if isinstance(position_risk_refs, dict) else None
        if isinstance(rep, dict):
            mode = str(rep.get("mode", "") or "").strip().lower()
            status = str(rep.get("status", "") or "").strip().upper()
            if mode == "enforce" and status == "FAIL":
                reasons.append("position_risk_no_go")
        steps.append({"step": "position_risk", "ts_ms": _now_ms(), "cfg": position_risk_cfg})

    risk_budget_refs: dict = {}
    risk_budget_gate = gates_cfg.get("risk_budget", {}) if isinstance(gates_cfg.get("risk_budget", {}), dict) else {}
    risk_budget_cfg = str(risk_budget_gate.get("cfg", "configs/risk_budget_policy.json") or "configs/risk_budget_policy.json")
    if _policy_bool(risk_budget_gate, "enabled", False):
        try:
            risk_budget_refs = _write_risk_budget_artifacts(out_root, risk_budget_cfg) or {}
        except Exception:
            risk_budget_refs = {}
        rep = risk_budget_refs.get("report") if isinstance(risk_budget_refs, dict) else None
        if isinstance(rep, dict):
            mode = str(rep.get("mode", "") or "").strip().lower()
            status = str(rep.get("status", "") or "").strip().upper()
            if mode == "enforce" and status == "FAIL":
                reasons.append("risk_budget_no_go")
        steps.append({"step": "risk_budget", "ts_ms": _now_ms(), "cfg": risk_budget_cfg})

    capacity_refs: dict = {}
    capacity_gate = gates_cfg.get("capacity_sensitivity", {}) if isinstance(gates_cfg.get("capacity_sensitivity", {}), dict) else {}
    capacity_cfg = str(capacity_gate.get("cfg", "configs/capacity_sensitivity_policy.json") or "configs/capacity_sensitivity_policy.json")
    if _policy_bool(capacity_gate, "enabled", False):
        try:
            capacity_refs = _write_capacity_sensitivity_artifacts(out_root, capacity_cfg) or {}
        except Exception:
            capacity_refs = {}
        rep = capacity_refs.get("report") if isinstance(capacity_refs, dict) else None
        if isinstance(rep, dict):
            mode = str(rep.get("mode", "") or "").strip().lower()
            status = str(rep.get("status", "") or "").strip().upper()
            if mode == "enforce" and status == "FAIL":
                reasons.append("capacity_sensitivity_no_go")
        steps.append({"step": "capacity_sensitivity", "ts_ms": _now_ms(), "cfg": capacity_cfg})

    roi_gate = gates_cfg.get("roi_baseline", {}) if isinstance(gates_cfg.get("roi_baseline", {}), dict) else {}
    roi_gate_cfg = str(roi_gate.get("cfg", "configs/roi_baseline_gate_policy_live.json") or "configs/roi_baseline_gate_policy_live.json")
    roi_gate_rep: dict | None = None
    if _policy_bool(roi_gate, "enabled", False):
        roi_enforce = _policy_bool(roi_gate, "enforce", True)
        argv = ["tools/roi_baseline_gate.py", "--output-dir", str(out_root), "--cfg", roi_gate_cfg, "--write-report"]
        exit_code = _run_module_main("tools.roi_baseline_gate", argv)
        roi_gate_rep = _read_json(out_root / "roi_baseline_gate_report.json")
        if (exit_code != 0 or not bool((roi_gate_rep or {}).get("ok", False))) and bool(roi_enforce):
            reasons.append("roi_baseline_no_go")
        steps.append({"step": "roi_baseline", "ts_ms": _now_ms(), "exit_code": int(exit_code), "enforce": bool(roi_enforce)})

    contracts_cfg = effective_policy.get("contracts", {}) if isinstance(effective_policy.get("contracts", {}), dict) else {}
    contracts_rep: dict | None = None
    if _policy_bool(contracts_cfg, "enabled", False):
        cfg_path = str(contracts_cfg.get("cfg", "configs/phase_e_artifact_contracts.json") or "configs/phase_e_artifact_contracts.json")
        argv = [
            "tools/artifact_contracts_check.py",
            "--output-dir",
            str(out_root),
            "--cfg",
            cfg_path,
            "--min-alert-interval-sec",
            str(_policy_int(contracts_cfg, "min_alert_interval_sec", 1800)),
        ]
        _run_module_main("tools.artifact_contracts_check", argv)
        contracts_rep = _read_json(out_root / "artifact_contracts_report.json")
        if not bool((contracts_rep or {}).get("ok", False)):
            reasons.append("artifact_contracts_no_go")
        steps.append({"step": "artifact_contracts", "ts_ms": _now_ms(), "ok": bool((contracts_rep or {}).get("ok", False))})

    cont_gate = gates_cfg.get("continuity", {}) if isinstance(gates_cfg.get("continuity", {}), dict) else {}
    if _policy_bool(cont_gate, "enabled", False):
        income_cap = _policy_int(cont_gate, "income_stale_cap_sec", 12 * 3600)
        enforce_codes = cont_gate.get("enforce_on_codes", ["income_cursor_missing", "income_cursor_stale"])
        enforce_codes = [str(x).strip() for x in enforce_codes if str(x).strip()] if isinstance(enforce_codes, list) else ["income_cursor_missing", "income_cursor_stale"]
        enforce = _policy_bool(cont_gate, "enforce", True)
        enforce_on_testnet = _policy_bool(cont_gate, "enforce_on_testnet", False)
        continuity_cfg_effective = {
            "enabled": True,
            "enforce": bool(enforce),
            "enforce_on_testnet": bool(enforce_on_testnet),
            "income_stale_cap_sec": int(income_cap),
            "enforce_on_codes": enforce_codes,
        }
        try:
            from tools.phase_e_continuity_check import build_continuity_report as build_phase_e_continuity_report
        except Exception:
            build_phase_e_continuity_report = None
        if callable(build_phase_e_continuity_report):
            try:
                continuity_rep = build_phase_e_continuity_report(
                    out_root,
                    window_minutes=180,
                    contracts_cfg=str(contracts_cfg.get("cfg", "configs/phase_e_artifact_contracts.json") if isinstance(contracts_cfg, dict) else "configs/phase_e_artifact_contracts.json"),
                    max_gate_age_sec=3600,
                    max_events_age_sec=900,
                    income_stale_cap_sec=int(income_cap),
                    require_decision_bundle=False,
                )
            except Exception:
                continuity_rep = {}
        else:
            continuity_rep = {}
        codes = set()
        for i in (continuity_rep.get("issues", []) if isinstance(continuity_rep, dict) else []):
            if isinstance(i, dict):
                c = str(i.get("code", "") or "").strip()
                if c:
                    codes.add(c)
        triggered = [c for c in enforce_codes if c in codes]
        steps.append({"step": "continuity_gate", "ts_ms": _now_ms(), "income_stale_cap_sec": int(income_cap), "enforce": bool(enforce), "triggered": triggered})
        if triggered and enforce and ((not is_testnet) or bool(enforce_on_testnet)):
            reasons.append("continuity_no_go")
        if triggered and (not is_testnet):
            continuity_action = {
                "action": "HOLD_UPGRADE",
                "reason": "continuity:income_unreliable",
                "detail": [f"triggered={triggered}"],
                "ref": (out_root / "phase_e_continuity_report.json").as_posix(),
            }

    guardrails_cfg = effective_policy.get("guardrails", {}) if isinstance(effective_policy.get("guardrails", {}), dict) else {}
    guardrails_rep: dict | None = None
    if _policy_bool(guardrails_cfg, "enabled", False):
        try:
            from tools.phase_e_guardrails import eval_guardrails
        except Exception:
            from phase_e_guardrails import eval_guardrails
        cfg_path = Path(str(guardrails_cfg.get("cfg", "configs/phase_e_guardrails.json") or "configs/phase_e_guardrails.json")).resolve()
        guardrails_rep = eval_guardrails(out_root, cfg_path)
        items = guardrails_rep.get("items", {}) if isinstance(guardrails_rep.get("items", {}), dict) else {}
        needed_default = ["error_budget", "capital_readiness", "exec_quality_redline", "cost_deviation_redline"]
        needed = guardrails_cfg.get("required_subset_testnet" if is_testnet else "required_subset", None)
        needed = needed if isinstance(needed, list) else []
        needed = [str(x) for x in needed if str(x).strip()]
        if not needed:
            needed = needed_default
        guard_ok = all(bool((items.get(k, {}) if isinstance(items.get(k, {}), dict) else {}).get("ok", False)) for k in needed)
        enforce_guard = _policy_bool(guardrails_cfg, "enforce", True)
        enforce_on_testnet = _policy_bool(guardrails_cfg, "enforce_on_testnet", False)
        if (not guard_ok) and enforce_guard and ((not is_testnet) or enforce_on_testnet):
            reasons.append("guardrails_no_go")
        guardrails_rep["ok_required_subset"] = bool(guard_ok)
        guardrails_rep["required_subset"] = needed
        steps.append({"step": "guardrails", "ts_ms": _now_ms(), "ok": bool(guard_ok)})

    ok = len(reasons) == 0

    if not ok and _policy_bool(actions_cfg, "pause_entries_on_no_go", True):
        if apply and (not is_testnet):
            _set_ops_pause(out_root, True, reason="phase_e_pipeline_no_go")
        steps.append(
            {
                "step": "pause_entries",
                "ts_ms": _now_ms(),
                "applied": bool(apply and (not is_testnet)),
                "reason": ("phase_e_pipeline_no_go_skipped_testnet" if (apply and is_testnet) else None),
            }
        )

    if apply and (not ok) and _policy_bool(actions_cfg, "write_alert_on_no_go", True):
        _append_alert(
            out_root,
            {
                "ts_ms": _now_ms(),
                "kind": "phase_e_pipeline",
                "severity": "CRITICAL",
                "status": "NO_GO",
                "reasons": reasons[:10],
            },
        )

    if apply and (not ok) and _policy_bool(actions_cfg, "apply_rollback", False):
        argv = ["tools/phase_e_auto_rollback.py"]
        _run_module_main("tools.phase_e_auto_rollback", argv)
        steps.append({"step": "auto_rollback", "ts_ms": _now_ms(), "applied": True})

    promote_action = None
    if ok and _policy_bool(promote_cfg, "enabled", False) and not bool(freeze):
        apply_promote = bool(apply) and _policy_bool(actions_cfg, "apply_promote", False)
        if (not apply_promote) and _policy_bool(actions_cfg, "apply_promote", False):
            if _policy_bool(actions_cfg, "auto_apply_promote", False) or _env_bool("PHASEE_AUTO_APPLY_PROMOTE", False):
                apply_promote = True
        if apply_promote and _env_bool("PHASEE_DISABLE_AUTO_APPLY_PROMOTE", False):
            apply_promote = False
        argv = [
            "tools/phase_e_auto_promote.py",
            "--required-consecutive",
            str(_policy_int(promote_cfg, "required_consecutive", 3)),
            "--shadow-cc-gate-cfg",
            str(promote_cfg.get("shadow_cc_gate_cfg", "configs/shadow_cc_gate_policy.json") or "configs/shadow_cc_gate_policy.json"),
            "--gate-max-age-sec",
            str(_policy_int(promote_cfg, "gate_max_age_sec", 6 * 3600)),
        ]
        if _policy_bool(promote_cfg, "refresh_now", False):
            argv.append("--refresh-now")
        if apply_promote:
            argv.append("--execute")
        _run_module_main("tools.phase_e_auto_promote", argv)
        pr = _read_json(out_root / "auto_promote_report.json")
        st = str(pr.get("status", "") or "").strip().upper() if isinstance(pr, dict) else ""
        applied0 = False
        try:
            applied0 = bool(((pr.get("applied", {}) or {}).get("applied"))) if isinstance(pr.get("applied", {}), dict) else False
        except Exception:
            applied0 = False
        steps.append({"step": "auto_promote", "ts_ms": _now_ms(), "applied": bool(applied0), "status": st or None})
        if st == "READY" and (not applied0):
            promote_action = {"action": "PROMOTE_CHALLENGER", "reason": "shadow_cc:READY", "detail": [], "ref": (out_root / "auto_promote_report.json").as_posix()}

    cap = _read_json(out_root / "capital_readiness_report.json")
    cap_decision = str(cap.get("decision", "") or "") if isinstance(cap, dict) else ""
    steps.append({"step": "capital_readiness", "ts_ms": _now_ms(), "decision": cap_decision})
    cap_ok = bool(cap.get("ok", False)) if isinstance(cap, dict) and cap else False
    cap_enforce = _policy_bool(upgrade_cfg, "enforce_capital_readiness", True)
    if isinstance(cap, dict) and cap and (not cap_ok) and bool(cap_enforce):
        reasons.append("capital_readiness_no_go")
        ok = False

    allow_upgrade = True
    if bool(cap_enforce):
        req_caps = upgrade_cfg.get("require_capital_readiness_decisions", None)
        if isinstance(req_caps, list):
            allowed = {str(x or "").strip().upper() for x in req_caps if str(x or "").strip()}
            if allowed:
                allow_upgrade = (cap_decision.strip().upper() in allowed)
                if not allow_upgrade:
                    reasons.append(f"capital_readiness_decision={cap_decision or 'UNKNOWN'} need={sorted(list(allowed))}")
                    ok = False
        else:
            req_cap = str(upgrade_cfg.get("require_capital_readiness_decision", "") or "").strip().upper()
            if req_cap:
                allow_upgrade = (cap_decision.strip().upper() == req_cap)
                if not allow_upgrade:
                    reasons.append(f"capital_readiness_decision={cap_decision or 'UNKNOWN'} need={req_cap}")
                    ok = False

    if ok and allow_upgrade and _policy_bool(upgrade_cfg, "enabled", True) and not (freeze and block_upgrade_on_freeze):
        apply_upgrade = bool(apply) and _policy_bool(actions_cfg, "apply_upgrade", False)
        if (not apply_upgrade) and _policy_bool(actions_cfg, "apply_upgrade", False):
            if _policy_bool(actions_cfg, "auto_apply_upgrade", False) or _env_bool("PHASEE_AUTO_APPLY_UPGRADE", False):
                apply_upgrade = True
        if apply_upgrade and _auto_upgrade_disabled():
            apply_upgrade = False
        argv = [
            "tools/phase_e_auto_upgrade.py",
            "--required-consecutive",
            str(_policy_int(upgrade_cfg, "required_consecutive", 8)),
            "--max-age-sec",
            str(_policy_int(upgrade_cfg, "max_age_sec", 3 * 3600)),
        ]
        if not apply_upgrade:
            argv.append("--dry-run")
        if upgrade_blocked_by_daily:
            steps.append({"step": "auto_upgrade", "ts_ms": _now_ms(), "applied": False, "note": "blocked_by_daily_gate"})
        else:
            _run_module_main("tools.phase_e_auto_upgrade", argv)
            steps.append({"step": "auto_upgrade", "ts_ms": _now_ms(), "applied": bool(apply_upgrade)})

    if apply and ok and _policy_bool(actions_cfg, "write_alert_on_go", False):
        _append_alert(out_root, {"ts_ms": _now_ms(), "kind": "phase_e_pipeline", "severity": "INFO", "status": "GO"})

    gate_last = _latest_production_gate_report(out_root)
    gate_ref = None
    if isinstance(gate_last, dict):
        run_id = str(gate_last.get("_run_id", "") or "").strip()
        if run_id:
            gate_ref = (out_root / "acceptance_runs" / run_id / "production_gate_report.json").as_posix()
    gate_profile = str(gate_last.get("profile", "") or "").strip() if isinstance(gate_last, dict) else ""
    seq_gate = _consecutive_production_gate_ok(
        out_root,
        gate_profile,
        max_age_sec=_policy_int(upgrade_cfg, "max_age_sec", 3 * 3600),
    )
    seq_gate["required_consecutive"] = _policy_int(upgrade_cfg, "required_consecutive", 8)

    rep = {
        "ts_ms": _now_ms(),
        "run_id": pipe_run_id,
        "output_dir": out_root.as_posix(),
        "stage": stage,
        "ok": bool(ok),
        "reasons": reasons,
        "freeze_change": bool(freeze),
        "producer": {"id": "phase_e_pipeline_controller", "run_id": pipe_run_id},
        "freeze_policy": {"suppress_publish_on_freeze": bool(suppress_publish_on_freeze), "block_upgrade_on_freeze": bool(block_upgrade_on_freeze)},
        "elapsed_ms": int(_now_ms() - t0),
        "steps": steps,
        "inputs": {"apply": bool(apply)},
        "refs": {
            **_refs_if_exists(
                out_root,
                {
                    "pipeline_report": "pipeline_report.json",
                    "error_budget_report": "error_budget_report.json",
                    "reconciliation_report": "reconciliation_report.jsonl",
                    "alpha_canary_gate_report": "alpha_canary_gate_report.json",
                    "capital_readiness_report": "capital_readiness_report.json",
                    "daily_attribution_report": "daily_attribution.json",
                    "cost_deviation_report": "cost_deviation_report.json",
                    "live_pnl_daily": "live_pnl_daily.csv",
                    "strategy_screening_report": "strategy_screening_report.json",
                    "strategy_screening_events": "strategy_screening_events.jsonl",
                    "exec_quality_redline_report": "exec_quality_redline_report.json",
                    "cost_deviation_redline_report": "cost_deviation_redline_report.json",
                    "notional_scaler_report": "notional_scaler_report.json",
                    "pump_fade_gate_report": "pump_fade_gate_report.json",
                    "tail_risk_gate_report": "tail_risk_gate_report.json",
                    "shadow_cc_gate_report": "shadow_cc_gate_report.json",
                    "auto_promote_report": "auto_promote_report.json",
                    "auto_promote_state": "auto_promote_state.json",
                    "champion_strategy_override": "champion_strategy_override.json",
                    "m14_profitability_report": "m14_profitability_report.json",
                    "roi_baseline_gate_report": "roi_baseline_gate_report.json",
                    "artifact_contracts_report": "artifact_contracts_report.json",
                    "research_stat_gate_report": "research_stat_gate_report.json",
                    "capacity_sensitivity_report": "capacity_sensitivity_report.json",
                    "plan_feasibility_report": "plan_feasibility_report.json",
                },
            ),
            **({k: v for k, v in (m14_calibration_refs or {}).items() if isinstance(v, str)} if isinstance(m14_calibration_refs, dict) else {}),
            **({k: v for k, v in (cost_floor_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(cost_floor_refs, dict) else {}),
            **({k: v for k, v in (data_quality_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(data_quality_refs, dict) else {}),
            **({k: v for k, v in (jsonl_budget_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(jsonl_budget_refs, dict) else {}),
            **({k: v for k, v in (squeeze_risk_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(squeeze_risk_refs, dict) else {}),
            **({k: v for k, v in (funding_risk_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(funding_risk_refs, dict) else {}),
            **({k: v for k, v in (liquidity_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(liquidity_refs, dict) else {}),
            **({k: v for k, v in (research_guardrails_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(research_guardrails_refs, dict) else {}),
            **({k: v for k, v in (risk_budget_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(risk_budget_refs, dict) else {}),
            **({k: v for k, v in (capacity_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(capacity_refs, dict) else {}),
            **({k: v for k, v in (position_risk_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(position_risk_refs, dict) else {}),
            **({k: v for k, v in (concentration_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(concentration_refs, dict) else {}),
            **({k: v for k, v in (concentration_after_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(concentration_after_refs, dict) else {}),
            **({k: v for k, v in (concentration_sizing_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(concentration_sizing_refs, dict) else {}),
            **({k: v for k, v in (plan_feasibility_refs or {}).items() if k != "suggested_actions" and isinstance(v, str)} if isinstance(plan_feasibility_refs, dict) else {}),
            **_phase4_observe_refs(out_root),
            **({"production_gate_report": gate_ref} if isinstance(gate_ref, str) and gate_ref and Path(gate_ref).exists() else {}),
        },
        "alpha_canary_gate": {"cfg": alpha_gate_cfg, "report": alpha_gate_rep},
        "exec_quality_redline_gate": {"cfg": execq_gate_cfg, "report": execq_gate_rep, "cap_age_sec": (int(execq_cap_age) if execq_cap_age is not None else None)},
        "cost_deviation_redline_gate": {"cfg": cost_gate_cfg, "report": cost_gate_rep, "cap_age_sec": (int(cost_cap_age) if cost_cap_age is not None else None)},
        "pump_fade_gate": {"cfg": pf_gate_cfg, "report": pf_gate_rep},
        "tail_risk_gate": {"cfg": tr_gate_cfg, "report": tr_gate_rep},
        "shadow_cc_gate": {"cfg": sh_gate_cfg, "report": sh_gate_rep},
        "profitability_gate": {"cfg": profit_gate_cfg, "report": profit_gate_rep},
        "data_quality_gate": {
            "cfg": data_quality_cfg,
            "report": (data_quality_refs.get("report") if isinstance(data_quality_refs, dict) else None),
        },
        "jsonl_budget_gate": {"cfg": jsonl_budget_cfg, "report": (jsonl_budget_refs.get("report") if isinstance(jsonl_budget_refs, dict) else None)},
        "squeeze_risk_gate": {"cfg": squeeze_cfg, "report": (squeeze_risk_refs.get("report") if isinstance(squeeze_risk_refs, dict) else None)},
        "funding_risk_gate": {"cfg": funding_cfg, "report": (funding_risk_refs.get("report") if isinstance(funding_risk_refs, dict) else None)},
        "liquidity_gate": {"cfg": liquidity_cfg, "report": (liquidity_refs.get("report") if isinstance(liquidity_refs, dict) else None)},
        "research_guardrails_gate": {
            "cfg": research_gate_cfg,
            "report": (research_guardrails_refs.get("report") if isinstance(research_guardrails_refs, dict) else None),
            "stat_report": (research_guardrails_refs.get("stat_report") if isinstance(research_guardrails_refs, dict) else None),
        },
        "capacity_sensitivity_gate": {"cfg": capacity_cfg, "report": (capacity_refs.get("report") if isinstance(capacity_refs, dict) else None)},
        "roi_baseline_gate": {"cfg": roi_gate_cfg, "report": roi_gate_rep},
        "continuity_gate": {"cfg": continuity_cfg_effective, "report": continuity_rep},
        "production_gate_last": {
            "run_id": (gate_last.get("_run_id") if isinstance(gate_last, dict) else None),
            "ts_ms": (gate_last.get("ts_ms") if isinstance(gate_last, dict) else None),
            "ok": (gate_last.get("ok") if isinstance(gate_last, dict) else None),
            "profile": (gate_last.get("profile") if isinstance(gate_last, dict) else None),
            "failed": (gate_last.get("failed") if isinstance(gate_last, dict) else None),
        }
        if isinstance(gate_last, dict)
        else None,
        "sequential": {"production_gate_consecutive_ok": seq_gate},
        "capital_readiness": {"present": bool(cap), "decision": cap_decision, "ok": cap.get("ok") if isinstance(cap, dict) else None},
        "artifact_contracts": {"cfg": contracts_cfg.get("cfg") if isinstance(contracts_cfg, dict) else None, "report": contracts_rep},
        "guardrails": {"cfg": guardrails_cfg.get("cfg") if isinstance(guardrails_cfg, dict) else None, "report": guardrails_rep},
    }
    try:
        if isinstance(rep.get("refs", {}), dict) and isinstance(continuity_rep, dict) and continuity_rep:
            rep["refs"]["phase_e_continuity_report"] = (out_root / "phase_e_continuity_report.json").as_posix()
    except Exception:
        pass
    try:
        if isinstance(rep.get("refs", {}), dict):
            p_exec = out_root / "execute_plan_result.json"
            if p_exec.exists():
                rep["refs"]["execute_plan_result"] = p_exec.as_posix()
            p_dry = out_root / "execute_plan_result_dry_run.json"
            if p_dry.exists():
                rep["refs"]["execute_plan_result_dry_run"] = p_dry.as_posix()
    except Exception:
        pass
    rep["daily_gate_latest"] = (
        {
            "path": daily.get("_path"),
            "date": daily.get("date"),
            "profile": daily.get("profile"),
            "gate_ok": daily.get("gate_ok"),
            "a_to_b_gate_ok": daily.get("a_to_b_gate_ok"),
            "phase_e_upgrade_gate_ok": daily.get("phase_e_upgrade_gate_ok"),
            "production_gate_ok": daily.get("production_gate_ok"),
            "apply_plan_ok": daily.get("apply_plan_ok"),
            "refs": {
                "a_to_b_gate_cfg": daily.get("a_to_b_gate_cfg"),
                "a_to_b_gate_report": daily.get("a_to_b_gate_report"),
                "phase_e_upgrade_gate_cfg": daily.get("phase_e_upgrade_gate_cfg"),
                "phase_e_upgrade_gate_report": daily.get("phase_e_upgrade_gate_report"),
                "b_stage_summary": daily.get("b_stage_summary"),
            },
        }
        if isinstance(daily, dict) and daily
        else None
    )
    extra_actions = []
    if isinstance(eb_action, dict) and eb_action:
        extra_actions.append(eb_action)
    if isinstance(health_action, dict) and health_action:
        extra_actions.append(health_action)
    if isinstance(exec_action, dict) and exec_action:
        extra_actions.append(exec_action)
    if isinstance(recon_action, dict) and recon_action:
        extra_actions.append(recon_action)
    if isinstance(only_reduce_action, dict) and only_reduce_action:
        extra_actions.append(only_reduce_action)
    if isinstance(execq_action, dict) and execq_action:
        extra_actions.append(execq_action)
    if isinstance(execq_entry_action, dict) and execq_entry_action:
        extra_actions.append(execq_entry_action)
    if isinstance(cost_action, dict) and cost_action:
        extra_actions.append(cost_action)
    if isinstance(cost_entry_action, dict) and cost_entry_action:
        extra_actions.append(cost_entry_action)
    if isinstance(profit_action, dict) and profit_action:
        extra_actions.append(profit_action)
    if isinstance(profit_driver_actions, list) and profit_driver_actions:
        extra_actions += [a for a in profit_driver_actions if isinstance(a, dict)]
    if isinstance(pf_action, dict) and pf_action:
        extra_actions.append(pf_action)
    if isinstance(pf_upgrade_action, dict) and pf_upgrade_action:
        extra_actions.append(pf_upgrade_action)
    if isinstance(tr_action, dict) and tr_action:
        extra_actions.append(tr_action)
    if isinstance(sh_action, dict) and sh_action:
        extra_actions.append(sh_action)
    if isinstance(promote_action, dict) and promote_action:
        extra_actions.append(promote_action)
    if isinstance(continuity_action, dict) and continuity_action:
        extra_actions.append(continuity_action)
    if isinstance(tr_action_enforce_only_reduce, dict) and tr_action_enforce_only_reduce:
        extra_actions.append(tr_action_enforce_only_reduce)
    if isinstance(cost_floor_refs, dict):
        extra_actions += list(cost_floor_refs.get("suggested_actions") or [])
    if isinstance(ns_gate_rep, dict):
        extra_actions += list(ns_gate_rep.get("suggested_actions") or [])
    if isinstance(data_quality_refs, dict):
        extra_actions += list(data_quality_refs.get("suggested_actions") or [])
    if isinstance(jsonl_budget_refs, dict):
        extra_actions += list(jsonl_budget_refs.get("suggested_actions") or [])
    if isinstance(squeeze_risk_refs, dict):
        extra_actions += list(squeeze_risk_refs.get("suggested_actions") or [])
    if isinstance(funding_risk_refs, dict):
        extra_actions += list(funding_risk_refs.get("suggested_actions") or [])
    if isinstance(liquidity_refs, dict):
        extra_actions += list(liquidity_refs.get("suggested_actions") or [])
    if isinstance(research_guardrails_refs, dict):
        extra_actions += list(research_guardrails_refs.get("suggested_actions") or [])
    if isinstance(risk_budget_refs, dict):
        extra_actions += list(risk_budget_refs.get("suggested_actions") or [])
    if isinstance(capacity_refs, dict):
        extra_actions += list(capacity_refs.get("suggested_actions") or [])
    if isinstance(position_risk_refs, dict):
        extra_actions += list(position_risk_refs.get("suggested_actions") or [])
    if isinstance(concentration_refs, dict):
        extra_actions += list(concentration_refs.get("suggested_actions") or [])
    if isinstance(concentration_after_refs, dict):
        extra_actions += list(concentration_after_refs.get("suggested_actions") or [])
    if isinstance(concentration_sizing_refs, dict):
        extra_actions += list(concentration_sizing_refs.get("suggested_actions") or [])
    rep["suggested_actions"] = merge_actions(list((daily_actions or []) + extra_actions))
    if isinstance(rep.get("refs", {}), dict) and isinstance(daily, dict) and daily:
        rep["refs"]["daily_summary"] = daily.get("_path")
        rep["refs"]["m17_a_to_b_gate_report"] = daily.get("a_to_b_gate_report")
        rep["refs"]["m16_phase_e_upgrade_gate_report"] = daily.get("phase_e_upgrade_gate_report")

    cfg_paths: list[str] = []
    cfg_paths.append(str(policy_path or "").strip())
    cfg_paths += [
        str(refresh_cfg.get("screening_cfg", "")),
        str(refresh_cfg.get("base_alpha_cfg", "")),
        str(refresh_cfg.get("plan_publish_alpha_cfg", "")),
        alpha_gate_cfg,
        pf_gate_cfg,
        tr_gate_cfg,
        execq_gate_cfg,
        cost_gate_cfg,
        profit_gate_cfg,
        roi_gate_cfg,
        data_quality_cfg,
        jsonl_budget_cfg,
        squeeze_cfg,
        funding_cfg,
        liquidity_cfg,
        research_gate_cfg,
        str(risk_budget_gate.get("cfg", "")),
        str(position_risk_gate.get("cfg", "")),
        concentration_cfg,
        str(concentration_sizing_gate.get("cfg", "")),
    ]
    rp_env = str(os.environ.get("RISK_POLICY_PATH", "") or "").strip()
    if rp_env:
        cfg_paths.append(rp_env)
    seen_paths: set[str] = set()
    cfg_paths_unique: list[str] = []
    for p in cfg_paths:
        s = str(p or "").strip()
        if not s or s in seen_paths:
            continue
        seen_paths.add(s)
        cfg_paths_unique.append(s)

    build_info = _read_json(_repo_root() / "build_info.json")
    rep["manifest"] = {
        "ts_ms": _now_ms(),
        "repo_content_hash": str(build_info.get("content_hash", "") or "") if isinstance(build_info, dict) else "",
        "cfg_files": _manifest_file_hashes(cfg_paths_unique),
        "risk_policy_path": rp_env or None,
        "data": {"snapshot_hash": None, "note": "No dataset snapshot hash is recorded by default; rely on OUTPUT_DIR artifacts + cfg hashes."},
    }
    rep["cfg_evidence"] = (rep.get("manifest", {}) or {}).get("cfg_files")
    return rep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--policy", default="configs/phase_e_pipeline_policy.json")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "/var/lib/quant-sosofl/phase_e_current"
    out_root = Path(out_dir).resolve()
    policy = _read_json(Path(str(args.policy)).resolve())
    if not policy:
        raise SystemExit("missing_policy")

    stage = _pipeline_stage(out_root, policy)
    stages_cfg = policy.get("stages", {}) if isinstance(policy.get("stages", {}), dict) else {}
    stage_override = stages_cfg.get(stage, {}) if isinstance(stages_cfg.get(stage, {}), dict) else {}
    effective_policy = _deep_merge(policy, stage_override)
    actions_cfg = effective_policy.get("actions", {}) if isinstance(effective_policy.get("actions", {}), dict) else {}
    apply_upgrade_requested = bool(args.apply) or (
        _policy_bool(actions_cfg, "apply_upgrade", False)
        and (_policy_bool(actions_cfg, "auto_apply_upgrade", False) or _env_bool("PHASEE_AUTO_APPLY_UPGRADE", False))
    )
    if _auto_upgrade_disabled():
        apply_upgrade_requested = bool(args.apply)

    if apply_upgrade_requested:
        try:
            from tools.phase_e_control_plane import acquire_control_plane_lock, control_plane_enforced, control_plane_unlocked
        except Exception:
            acquire_control_plane_lock = None
            control_plane_enforced = lambda: False
            control_plane_unlocked = lambda: True
        if bool(control_plane_enforced()):
            if not bool(control_plane_unlocked()):
                raise SystemExit(
                    "PHASEE_CONTROL_PLANE locked (set PHASEE_CONTROL_PLANE_UNLOCK=1 and matching TOKEN/TOKEN_CONFIRM)"
                )
            if callable(acquire_control_plane_lock):
                ok, reason = acquire_control_plane_lock()
                if not ok:
                    raise SystemExit(f"PHASEE_CONTROL_PLANE busy: {reason}")

    rep = build_pipeline_report(out_root, policy, apply=bool(args.apply), policy_path=str(args.policy))
    try:
        from tools.phase_e_soft_gate_report import build_soft_gate_report

        soft = build_soft_gate_report(out_root, window_hours=24, stats_window_hours=24 * 14)
        _write_json(out_root / "phase_e_soft_gate_report.json", soft)
        _append_jsonl(out_root / "soft_gate_events.jsonl", {"ts_ms": soft.get("ts_ms"), "mode": "soft", "would_block": soft.get("would_block", [])})
        if isinstance(rep.get("refs", {}), dict):
            rep["refs"]["phase_e_soft_gate_report"] = "phase_e_soft_gate_report.json"
        rep["soft_gates"] = {"mode": "soft", "would_block": soft.get("would_block", []), "stats": soft.get("stats", {})}
    except Exception as e:
        _append_jsonl(out_root / "pipeline_events.jsonl", {"ts_ms": rep.get("ts_ms"), "kind": "SOFT_GATE_REPORT_FAILED", "error": str(e)[:500]})
    try:
        cg = rep.get("continuity_gate", {}) if isinstance(rep.get("continuity_gate", {}), dict) else {}
        cont = cg.get("report") if isinstance(cg.get("report", None), dict) else None
        if isinstance(cont, dict) and cont:
            _write_json(out_root / "phase_e_continuity_report.json", cont)
            _append_jsonl(out_root / "pipeline_events.jsonl", {"ts_ms": cont.get("ts_ms"), "kind": "CONTINUITY_REPORT", "ok": cont.get("ok"), "issues": cont.get("issues")})
            if isinstance(rep.get("refs", {}), dict):
                rep["refs"]["phase_e_continuity_report"] = "phase_e_continuity_report.json"
    except Exception as e:
        _append_jsonl(out_root / "pipeline_events.jsonl", {"ts_ms": rep.get("ts_ms"), "kind": "CONTINUITY_REPORT_FAILED", "error": str(e)[:500]})
    _write_json(out_root / "pipeline_report.json", rep)
    _append_jsonl(out_root / "pipeline_events.jsonl", rep)
    bundle = build_decision_bundle(rep)
    try:
        event = {
            "ts_ms": bundle.get("ts_ms"),
            "schema_version": bundle.get("schema_version"),
            "signals_version": bundle.get("signals_version"),
            "actions_version": bundle.get("actions_version"),
            "stage": bundle.get("stage"),
            "decision": bundle.get("decision"),
            "action": bundle.get("action"),
            "ok": bundle.get("ok"),
            "freeze_change": bundle.get("freeze_change"),
            "reasons": bundle.get("reasons"),
            "signals": (
                {
                    k: {"ok": (v.get("ok") if isinstance(v, dict) else None), "category": (v.get("category") if isinstance(v, dict) else None)}
                    for k, v in (bundle.get("signals") or {}).items()
                    if isinstance(k, str)
                }
                if isinstance(bundle.get("signals", {}), dict)
                else {}
            ),
            "suggested_actions": (
                [str(a.get("action")) for a in (bundle.get("suggested_actions") or []) if isinstance(a, dict) and str(a.get("action", "") or "").strip()]
                if isinstance(bundle.get("suggested_actions", []), list)
                else []
            ),
        }
        _append_jsonl(out_root / "decision_bundle_events.jsonl", event)
        if isinstance(bundle.get("refs", {}), dict):
            bundle["refs"]["decision_bundle_events"] = "decision_bundle_events.jsonl"
    except Exception:
        pass
    _write_json(out_root / "decision_bundle.json", bundle)
    summary = build_decision_summary(bundle)
    _write_json(out_root / "decision_summary.json", summary)
    md = "\n".join(
        [
            "# Phase E Decision Summary",
            "",
            f"- ts_ms: {summary.get('ts_ms')}",
            f"- headline: {summary.get('headline')}",
            "",
            "## Why",
            *([f"- {x}" for x in (summary.get("why") or [])] or ["- (none)"]),
            "",
            "## Next Actions",
            *([f"- {x}" for x in (summary.get("next_actions") or [])] or ["- (none)"]),
            "",
            "## Refs",
            *(
                [f"- {r.get('name')}: {r.get('path')}" for r in (summary.get("refs") or []) if isinstance(r, dict)]
                or ["- (none)"]
            ),
            "",
        ]
    )
    (out_root / "decision_summary.md").write_text(md, encoding="utf-8")
    state = {
        "ts_ms": rep.get("ts_ms"),
        "stage": rep.get("stage"),
        "ok": rep.get("ok"),
        "freeze_change": rep.get("freeze_change"),
        "reasons": rep.get("reasons"),
        "last_report": "pipeline_report.json",
    }
    _write_json(out_root / "pipeline_state.json", state)
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())
