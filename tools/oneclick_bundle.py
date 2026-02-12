from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from tools.action_protocol import NextActionKind, backfill_mode_from_suggested, suggested_to_next_kind, make_next


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_json_file(path: Path) -> dict | None:
    if not path.exists() or not path.is_file():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _to_int(x) -> int | None:
    if x is None:
        return None
    try:
        return int(x)
    except Exception:
        return None


def _p(path: Path) -> str:
    try:
        return str(path.resolve()).replace("\\", "/")
    except Exception:
        return str(path).replace("\\", "/")


def _read_jsonl_tail(path: Path, max_bytes: int = 512 * 1024) -> list[dict]:
    if not path.exists() or not path.is_file():
        return []
    try:
        size = int(path.stat().st_size or 0)
    except Exception:
        size = 0
    start = 0
    if size > max_bytes:
        start = max(0, size - max_bytes)
    try:
        with path.open("rb") as f:
            if start:
                f.seek(start)
            b = f.read(size - start if size > start else max_bytes)
    except Exception:
        return []
    try:
        text = b.decode("utf-8")
    except Exception:
        text = b.decode("utf-8", errors="replace")
    rows: list[dict] = []
    for ln in text.splitlines():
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


def _latest_jsonl_obj(path: Path) -> dict | None:
    rows = _read_jsonl_tail(path)
    last = None
    last_ts = None
    for r in rows:
        ts = _to_int(r.get("ts_ms", None))
        if ts is None:
            continue
        if last_ts is None or ts >= last_ts:
            last_ts = ts
            last = r
    return last if isinstance(last, dict) else None


def _latest_kind_obj(rows: list[dict], *, kind: str) -> dict | None:
    k = str(kind or "").strip()
    if not k:
        return None
    best = None
    best_ts = None
    for r in rows[::-1]:
        if not isinstance(r, dict):
            continue
        if str(r.get("kind", "") or "").strip().upper() != k.upper():
            continue
        ts = _to_int(r.get("ts_ms", None))
        if ts is None:
            continue
        if best_ts is None or ts >= best_ts:
            best_ts = ts
            best = r
    return best if isinstance(best, dict) else None


def _latest_kind_fail_obj(rows: list[dict], *, kind: str) -> dict | None:
    k = str(kind or "").strip()
    if not k:
        return None
    best = None
    best_ts = None
    for r in rows[::-1]:
        if not isinstance(r, dict):
            continue
        if str(r.get("kind", "") or "").strip().upper() != k.upper():
            continue
        if r.get("ok", None) is not False:
            continue
        ts = _to_int(r.get("ts_ms", None))
        if ts is None:
            continue
        if best_ts is None or ts >= best_ts:
            best_ts = ts
            best = r
    return best if isinstance(best, dict) else None


def _internal_only_reduce_24h_summary(rows: list[dict], *, now_ms: int, window_ms: int = 24 * 3600 * 1000) -> dict:
    cut = int(now_ms) - int(window_ms)
    patterns = [
        "execute_plan_missing_stop_confirm_failed",
        "execute_plan_missing_stop",
        "ClientOrderId is duplicated",
        "Stop price less than zero",
    ]
    codes = {
        "EXECUTE_PLAN_MISSING_STOP_CONFIRM_FAILED": "execute_plan_missing_stop_confirm_failed",
        "EXECUTE_PLAN_MISSING_STOP": "execute_plan_missing_stop",
    }
    counts: dict[str, int] = {p: 0 for p in patterns}
    latest_ts: dict[str, int] = {}
    total = 0
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        if str(r.get("new_mode", "") or "").strip().upper() != "ONLY_REDUCE":
            continue
        ts = _to_int(r.get("ts_ms", None))
        if ts is None or int(ts) < cut:
            continue
        reason = str(r.get("reason", "") or "")
        reason_code = str(r.get("reason_code", "") or "").strip().upper()
        if reason_code and reason_code in codes:
            key = codes[reason_code]
            counts[key] = int(counts.get(key, 0) or 0) + 1
            latest_ts[key] = max(int(latest_ts.get(key, 0) or 0), int(ts))
            total += 1
            continue
        hit = None
        for p in patterns:
            if p in reason:
                hit = p
                break
        if hit:
            counts[hit] = int(counts.get(hit, 0) or 0) + 1
            latest_ts[hit] = max(int(latest_ts.get(hit, 0) or 0), int(ts))
            total += 1
    return {"window_hours": float(window_ms) / 3600_000.0, "total": int(total), "counts": counts, "latest_ts": latest_ts}


def _nonzero_items(d: dict) -> dict:
    if not isinstance(d, dict):
        return {}
    out: dict = {}
    for k, v in d.items():
        try:
            if int(v) != 0:
                out[k] = v
        except Exception:
            continue
    return out


def _binance_connectivity_brief(ev: dict | None) -> dict | None:
    if not isinstance(ev, dict):
        return None
    ts_ms = _to_int(ev.get("ts_ms", None))
    ok = ev.get("ok", None)
    ok = bool(ok) if ok is not None else None
    results = ev.get("results", [])
    results = results if isinstance(results, list) else []
    failed = None
    for r in results:
        if not isinstance(r, dict):
            continue
        if r.get("ok", None) is False:
            failed = r
            break
    fail_probe = str((failed or {}).get("probe", "") or "").strip() or None
    fail_ms = _to_int((failed or {}).get("ms", None))
    fail_err = str((failed or {}).get("error", "") or "").strip()
    if fail_err:
        fail_err = fail_err[:220]
    else:
        fail_err = None
    cls = (failed or {}).get("class", {}) if isinstance((failed or {}).get("class", {}), dict) else {}
    category = str(cls.get("category", "") or "").strip() or None
    hint = str(cls.get("hint", "") or "").strip() or None

    skew_ms = None
    for r in results:
        if not isinstance(r, dict) or r.get("ok", None) is not True:
            continue
        sample = r.get("sample", {}) if isinstance(r.get("sample", {}), dict) else {}
        st = _to_int(sample.get("serverTime", None))
        lt = _to_int(sample.get("localTime", None))
        if st is not None and lt is not None and st > 0 and lt > 0:
            skew_ms = int(st - lt)
            break

    return {
        "ts_ms": ts_ms,
        "ok": ok,
        "failed_probe": fail_probe,
        "failed_ms": fail_ms,
        "failed_error": fail_err,
        "failed_category": category,
        "failed_hint": hint,
        "time_skew_ms": skew_ms,
    }


def _binance_private_probe_brief(ev: dict | None) -> dict | None:
    if not isinstance(ev, dict):
        return None
    ts_ms = _to_int(ev.get("ts_ms", None))
    ok = ev.get("ok", None)
    ok = bool(ok) if ok is not None else None
    open_orders_ok = ev.get("open_orders_ok", None)
    open_orders_ok = bool(open_orders_ok) if open_orders_ok is not None else None
    positions_ok = ev.get("positions_ok", None)
    positions_ok = bool(positions_ok) if positions_ok is not None else None
    results = ev.get("results", [])
    results = results if isinstance(results, list) else []
    failed = None
    for r in results:
        if not isinstance(r, dict):
            continue
        if r.get("ok", None) is False:
            failed = r
            break
    fail_probe = str((failed or {}).get("probe", "") or "").strip() or None
    fail_ms = _to_int((failed or {}).get("ms", None))
    fail_err = str((failed or {}).get("error", "") or "").strip()
    if fail_err:
        fail_err = fail_err[:220]
    else:
        fail_err = None
    cls = (failed or {}).get("class", {}) if isinstance((failed or {}).get("class", {}), dict) else {}
    category = str(cls.get("category", "") or "").strip() or None
    hint = str(cls.get("hint", "") or "").strip() or None

    return {
        "ts_ms": ts_ms,
        "ok": ok,
        "open_orders_ok": open_orders_ok,
        "positions_ok": positions_ok,
        "failed_probe": fail_probe,
        "failed_ms": fail_ms,
        "failed_error": fail_err,
        "failed_category": category,
        "failed_hint": hint,
    }


def _recon_brief(last: dict | None) -> dict | None:
    if not isinstance(last, dict):
        return None
    return {
        "ts_ms": _to_int(last.get("ts_ms", None)),
        "ok": (bool(last.get("ok")) if last.get("ok", None) is not None else None),
        "severity": (str(last.get("severity", "") or "").strip() or None),
        "counts": (last.get("counts") if isinstance(last.get("counts", None), dict) else None),
        "diffs": (last.get("diffs") if isinstance(last.get("diffs", None), list) else None),
    }


def _run_json(script_rel: str, argv: list[str], *, output_dir: str, timeout_sec: float, allow_nonzero: bool = False) -> dict:
    root = _repo_root()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(root)
    env["OUTPUT_DIR"] = str(output_dir)
    p = subprocess.run(
        [sys.executable, str((root / script_rel).resolve()), *argv],
        cwd=str(root),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=float(timeout_sec),
    )
    if p.returncode != 0 and not bool(allow_nonzero):
        raise RuntimeError(f"script_failed:{script_rel}:{p.returncode}")
    try:
        obj = json.loads((p.stdout or "").strip() or "{}")
    except Exception:
        raise RuntimeError(f"invalid_json:{script_rel}")
    if not isinstance(obj, dict):
        raise RuntimeError(f"invalid_payload:{script_rel}")
    if bool(allow_nonzero):
        obj.setdefault("_returncode", int(p.returncode))
    return obj


def _derive_advice(status: dict, conclude: dict, resume: dict) -> list[str]:
    adv: list[str] = []
    st = (status or {}).get("status", {}) if isinstance((status or {}).get("status", {}), dict) else {}
    pause_entries = bool(st.get("pause_entries", False))
    gate_ok = st.get("gate_ok", None)
    sev = (status or {}).get("evidence", {}) if isinstance((status or {}).get("evidence", {}), dict) else {}
    cap_ev = sev.get("capital_readiness", {}) if isinstance(sev.get("capital_readiness", {}), dict) else {}
    cap_decision = str(cap_ev.get("decision", "") or "").strip().upper() or None
    cap_cd = cap_ev.get("unlock_countdown", None) if isinstance(cap_ev, dict) else None
    allowed = bool((resume or {}).get("allowed", False))
    blockers = (resume or {}).get("blockers", [])
    blockers = blockers if isinstance(blockers, list) else []
    cst = str((conclude or {}).get("status", "") or "UNKNOWN")

    if pause_entries:
        if allowed:
            adv.append("pause_entries=true 且恢复判定通过：可执行恢复开仓（仅在你确认风险后 apply）")
        else:
            s = ",".join(str(x) for x in blockers[:6] if x)
            adv.append(f"pause_entries=true 但恢复判定未通过：先解决 blockers={s or 'unknown'}")
    else:
        adv.append("pause_entries=false：当前允许开仓，不需要恢复动作")

    if gate_ok is False:
        adv.append("gate_ok=false：不要升档/放量，优先修复门禁失败项并保持可回滚")

    if cap_decision == "BLOCK":
        if isinstance(cap_cd, dict) and cap_cd.get("unlock_in_sec", None) is not None:
            s = int(cap_cd.get("unlock_in_sec", 0) or 0)
            mins = round(s / 60.0, 1)
            adv.append(f"capital_readiness=BLOCK：若 internal 不再新增，预计 {mins} 分钟后自然解锁")
        else:
            adv.append("capital_readiness=BLOCK：优先清零 internal only-reduce 触发点或等待窗口滚动")

    if cst.startswith("HOLD"):
        adv.append("conclude=HOLD：先积累执行样本与稳定性证据，再考虑升级")
    if cst.startswith("INSUFFICIENT"):
        adv.append("conclude=INSUFFICIENT_DATA：先保证产物连续刷新（healthcheck/execute_plan_result/daily_reports）")

    return adv[:3]


def _bundle_blockers(*, conclude: dict, resume: dict, day0: dict, stop: dict, status: dict) -> list[str]:
    out: list[str] = []
    cst = str((conclude or {}).get("status", "") or "UNKNOWN").strip()
    if cst and not cst.startswith("READY"):
        reasons = (conclude or {}).get("reasons", [])
        reasons = reasons if isinstance(reasons, list) else []
        for r in reasons[:8]:
            s = str(r or "").strip()
            if s:
                out.append(f"conclude:{s}")

    for key, obj in (("day0", day0), ("stop", stop)):
        bs = (obj or {}).get("blockers", [])
        bs = bs if isinstance(bs, list) else []
        for b in bs[:12]:
            s = str(b or "").strip()
            if s:
                out.append(f"{key}:{s}")

    st = (status or {}).get("status", {}) if isinstance((status or {}).get("status", {}), dict) else {}
    pause_entries = bool(st.get("pause_entries", False))
    ops_pause_reason = str(st.get("ops_pause_reason", "") or "").strip().lower()
    if pause_entries:
        rbs = (resume or {}).get("blockers", [])
        rbs = rbs if isinstance(rbs, list) else []
        for b in rbs[:8]:
            s = str(b or "").strip()
            if s:
                out.append(f"resume:{s}")

    sev = (status or {}).get("evidence", {}) if isinstance((status or {}).get("evidence", {}), dict) else {}
    bc = sev.get("binance_connectivity", {}) if isinstance(sev.get("binance_connectivity", {}), dict) else {}
    bc_ok = bc.get("ok", None)
    if bc_ok is False and (pause_entries or "connectivity_failed" in ops_pause_reason):
        probe = str(bc.get("failed_probe", "") or "").strip() or "unknown"
        cat = str(bc.get("failed_category", "") or "").strip() or "UNKNOWN"
        out.append(f"connectivity:fail:{probe}:{cat}")
    bpp = sev.get("binance_private_probe", {}) if isinstance(sev.get("binance_private_probe", {}), dict) else {}
    bpp_ok = bpp.get("ok", None)
    if bpp_ok is False and (pause_entries or "connectivity_failed" in ops_pause_reason):
        probe = str(bpp.get("failed_probe", "") or "").strip() or "unknown"
        cat = str(bpp.get("failed_category", "") or "").strip() or "UNKNOWN"
        out.append(f"private_probe:fail:{probe}:{cat}")
    cap_ev = sev.get("capital_readiness", {}) if isinstance(sev.get("capital_readiness", {}), dict) else {}
    cap_decision = str(cap_ev.get("decision", "") or "").strip().upper() or None
    cap_cd = cap_ev.get("unlock_countdown", None) if isinstance(cap_ev, dict) else None
    if cap_decision == "BLOCK":
        out.append("capital_readiness:BLOCK")
        if isinstance(cap_cd, dict) and cap_cd.get("unlock_in_sec", None) is not None:
            s = int(cap_cd.get("unlock_in_sec", 0) or 0)
            mins = round(s / 60.0, 1)
            out.append(f"capital_readiness:unlock_in_min={mins}")
    uniq: list[str] = []
    for x in out:
        if x not in uniq:
            uniq.append(x)
    return uniq[:16]


def _decision_bundle_gate(decision_bundle: dict, gate_ok_recent: bool | None) -> tuple[bool, str]:
    if not isinstance(decision_bundle, dict) or not decision_bundle:
        return False, "missing_decision_bundle"
    decision = str(decision_bundle.get("decision", "") or "").strip().upper()
    action = str(decision_bundle.get("action", "") or "").strip().upper()
    freeze_change = bool(decision_bundle.get("freeze_change", False))
    suggested = decision_bundle.get("suggested_actions", [])
    suggested = suggested if isinstance(suggested, list) else []
    deny = {
        "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO",
        "BLOCK",
        "HOLD",
        "PAUSE_ENTRIES",
        "ONLY_REDUCE",
        "FLATTEN",
    }
    for a in suggested:
        if not isinstance(a, dict):
            continue
        nm = str(a.get("action", "") or "").strip().upper()
        if nm == "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO" and gate_ok_recent is True:
            continue
        if nm in deny:
            return False, f"suggested_action={nm}"
    if freeze_change:
        return False, "freeze_change=true"
    if decision != "GO":
        return False, f"decision={decision or 'UNKNOWN'}"
    if action and action != "CONTINUE":
        return False, f"action={action}"
    return True, "PASS"


def _decision_bundle_upgrade_hint(decision_bundle: dict) -> tuple[bool, str]:
    if not isinstance(decision_bundle, dict) or not decision_bundle:
        return False, "missing_decision_bundle"
    suggested = decision_bundle.get("suggested_actions", [])
    suggested = suggested if isinstance(suggested, list) else []
    for a in suggested:
        if not isinstance(a, dict):
            continue
        nm = str(a.get("action", "") or "").strip().upper()
        if nm in {"DO_NOT_UPGRADE", "HOLD_UPGRADE"}:
            reason = str(a.get("reason", "") or "").strip()
            if reason:
                return False, f"{nm}:{reason}"
            return False, f"{nm}"
    return True, "PASS"

def _canonical_output_dir_candidates() -> list[Path]:
    if os.name == "nt":
        return []
    return [
        Path("/var/lib/quant-sosofl/phase_e_current"),
    ]


def _has_min_runtime_artifacts(out_root: Path) -> bool:
    if not out_root.exists():
        return False
    required = [
        out_root / "healthcheck.json",
        out_root / "executor_events.jsonl",
        out_root / "live_pnl_snapshot.jsonl",
    ]
    return all(p.exists() and p.is_file() for p in required)


def _detect_output_dir_misuse(out_root: Path) -> dict | None:
    try:
        out_root = out_root.resolve()
    except Exception:
        out_root = Path(str(out_root))
    if _has_min_runtime_artifacts(out_root):
        return None
    for cand in _canonical_output_dir_candidates():
        if _has_min_runtime_artifacts(cand):
            return {"suspect_output_dir": out_root.as_posix(), "suggested_output_dir": cand.as_posix()}
    return None


def _read_build_info_hash(out_root: Path) -> dict | None:
    bi = _read_json_file(out_root / "build_info.json")
    if not isinstance(bi, dict):
        return None
    h = str(bi.get("content_hash", "") or "").strip()
    if not h:
        return None
    return {
        "ok": True,
        "hash": h,
        "source": "build_info",
        "build_info": {"path": _p(out_root / "build_info.json"), "version": bi.get("version", None), "git_hash": bi.get("git_hash", None)},
    }


def _repo_content_hash() -> dict:
    try:
        from tools.repo_fingerprint import compute_content_hash
        from tools.repo_fingerprint import _repo_root as fp_repo_root

        h, n = compute_content_hash(fp_repo_root())
        return {"ok": True, "hash": h, "files": int(n), "source": "computed"}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


def _repo_hash_check(out_root: Path) -> dict | None:
    expected = str(os.environ.get("EXPECTED_REPO_CONTENT_HASH", "") or "").strip()
    include = str(os.environ.get("ONECLICK_INCLUDE_REPO_HASH", "") or "").strip().upper() in {"1", "TRUE", "YES", "Y", "ON"}
    if not expected and not include:
        return None
    rep = _read_build_info_hash(out_root) or _repo_content_hash()
    if not rep.get("ok", False):
        rep["expected"] = expected or None
        rep["match"] = None
        return rep
    actual = str(rep.get("hash", "") or "").strip()
    rep["expected"] = expected or None
    rep["match"] = (bool(expected) and actual == expected) if expected else None
    return rep


def _ops_heartbeat_check(out: str, *, timeout_sec: float) -> dict:
    max_age = str(os.environ.get("M19_UNATTENDED_MAX_AGE_SEC", "") or "").strip()
    if not max_age:
        max_age = "2400"
    argv = ["--output-dir", out]
    if max_age:
        argv += ["--max-age-sec", max_age]
    return _run_json(
        "tools/m19_unattended_ops_check.py",
        argv,
        output_dir=out,
        timeout_sec=timeout_sec,
        allow_nonzero=True,
    )

def _should_check_ops_heartbeat(out_root: Path, flag: bool | None) -> bool:
    if flag is False:
        return False
    if flag is True:
        return True
    if os.name == "nt":
        return False
    try:
        p = out_root.resolve().as_posix()
    except Exception:
        p = out_root.as_posix()
    return p == "/var/lib/quant-sosofl/phase_e_current"


def _derive_verdict_and_next(*, conclude: dict, resume: dict, day0: dict, stop: dict, status: dict, decision_bundle: dict) -> tuple[str, str, str]:
    st = (status or {}).get("status", {}) if isinstance((status or {}).get("status", {}), dict) else {}
    pause_entries = bool(st.get("pause_entries", False))
    gate_ok_recent = st.get("gate_ok", None)

    concl_status = str((conclude or {}).get("status", "") or "UNKNOWN").strip() or "UNKNOWN"
    day0_ready = bool((day0 or {}).get("ready", False))
    stop_ready = bool((stop or {}).get("ready", False))
    resume_allowed = bool((resume or {}).get("allowed", False))

    blockers = _bundle_blockers(conclude=conclude, resume=resume, day0=day0, stop=stop, status=status)
    db_ok, db_msg = _decision_bundle_gate(decision_bundle, gate_ok_recent=bool(gate_ok_recent) if gate_ok_recent is not None else None)
    if not db_ok:
        blockers = [*blockers, f"decision_bundle:{db_msg}"]
    blockers_s = ",".join(str(x) for x in blockers) if blockers else "none"

    if not db_ok:
        return "NO_GO", "HOLD_BY_DECISION_BUNDLE", blockers_s
    if not stop_ready:
        return "NO_GO", "FIX_STOP_CHAIN", blockers_s
    if not day0_ready:
        return "NO_GO", "WAIT_DAY0_SAMPLE", blockers_s
    if pause_entries:
        if resume_allowed:
            return "GO", "RESUME_APPLY_OK", blockers_s
        return "NO_GO", "RESUME_BLOCKED", blockers_s
    if not concl_status.startswith("READY"):
        return "GO", "HOLD_UPGRADE", blockers_s

    up_ok, up_msg = _decision_bundle_upgrade_hint(decision_bundle)
    if not up_ok:
        blockers = [*blockers, f"decision_bundle:{up_msg}"]
        blockers_s = ",".join(str(x) for x in blockers) if blockers else "none"
        if up_msg.startswith("DO_NOT_UPGRADE"):
            return "GO", "DO_NOT_UPGRADE", blockers_s
        return "GO", "HOLD_UPGRADE", blockers_s
    return "GO", "UPGRADE_OK", blockers_s


def _date_range_from_detail(detail: object) -> tuple[str | None, str | None]:
    if not isinstance(detail, list):
        return None, None
    dates = [str(x) for x in detail if isinstance(x, (str, int)) and str(x).strip()]
    dates = [d for d in dates if len(d) == 8 and d.isdigit()]
    if not dates:
        return None, None
    return min(dates), max(dates)


def _continuity_next_override(action: str, continuity: dict) -> dict | None:
    a = str(action or "").strip().upper()
    if a in {"RESUME_APPLY_OK", "RESUME_BLOCKED", "FIX_STOP_CHAIN", "WAIT_DAY0_SAMPLE", "HOLD_BY_DECISION_BUNDLE", "HOLD_BY_OPS_HEARTBEAT"}:
        return None

    actions = continuity.get("suggested_actions", []) if isinstance(continuity.get("suggested_actions", []), list) else []
    actions = [x for x in actions if isinstance(x, dict) and str(x.get("action", "") or "").strip()]
    chosen = None
    for x in actions:
        act = str(x.get("action", "") or "").strip()
        if suggested_to_next_kind(act) == NextActionKind.DAILY_REPORTS_BACKFILL:
            chosen = x
            break
    if not chosen:
        return None
    start, end = _date_range_from_detail(chosen.get("detail"))
    if not start or not end:
        return None
    act = str(chosen.get("action", "") or "").strip()
    mode, overwrite = backfill_mode_from_suggested(act)
    extra = " --overwrite" if overwrite else ""
    return make_next(
        kind=NextActionKind.DAILY_REPORTS_BACKFILL,
        source="continuity",
        params={"start_date": start, "end_date": end, "mode": mode, "overwrite": bool(overwrite)},
        line=f'NEXT python -m tools.daily_reports_backfill --output-dir "$OUTPUT_DIR" --start-date {start} --end-date {end} --mode {mode}{extra}',
    )


def _next_action_struct(action: str, continuity: dict | None = None) -> dict:
    if isinstance(continuity, dict) and continuity:
        ov = _continuity_next_override(action, continuity)
        if isinstance(ov, dict) and str(ov.get("line", "") or "").strip():
            return ov
    a = str(action or "").strip().upper()
    if a == "RESUME_APPLY_OK":
        return make_next(kind=NextActionKind.RESUME_APPLY, source="default", params={"apply": True}, line='NEXT python -m tools.oneclick_resume --output-dir "$OUTPUT_DIR" --apply')
    if a == "UPGRADE_OK":
        return make_next(kind=NextActionKind.AUTO_UPGRADE_DRY_RUN, source="default", params={"dry_run": True}, line='NEXT python -m tools.phase_e_auto_upgrade --dry-run')
    if a in {"HOLD_UPGRADE", "DO_NOT_UPGRADE"}:
        return make_next(kind=NextActionKind.CONTINUE_SOAK, source="default", params={}, line="NEXT continue soak; clear decision_bundle upgrade blockers then rerun")
    if a == "FIX_STOP_CHAIN":
        return make_next(kind=NextActionKind.FIX_STOP_CHAIN, source="default", params={}, line="NEXT set USE_ALGO_STOP=1; restart executor-loop; rerun oneclick_stop")
    if a == "WAIT_DAY0_SAMPLE":
        return make_next(kind=NextActionKind.WAIT_DAY0_SAMPLE, source="default", params={}, line="NEXT wait for real fills/fees then rerun oneclick_day0")
    if a == "RESUME_BLOCKED":
        return make_next(
            kind=NextActionKind.INSPECT_RESUME_BLOCKERS,
            source="default",
            params={},
            line='NEXT inspect resume blockers; rerun python -m tools.oneclick_resume --output-dir "$OUTPUT_DIR"',
        )
    return make_next(kind=NextActionKind.CONTINUE, source="default", params={}, line="NEXT continue")


def _requirements(status: dict, conclude: dict, resume: dict, day0: dict, stop: dict, decision_bundle: dict) -> dict:
    st = (status or {}).get("status", {}) if isinstance((status or {}).get("status", {}), dict) else {}
    pause_entries = bool(st.get("pause_entries", False))
    concl_status = str((conclude or {}).get("status", "") or "UNKNOWN").strip() or "UNKNOWN"
    concl_ok = concl_status.startswith("READY")

    day0_ok = bool((day0 or {}).get("ready", False))
    day0_blockers = (day0 or {}).get("blockers", [])
    day0_blockers = day0_blockers if isinstance(day0_blockers, list) else []

    stop_ok = bool((stop or {}).get("ready", False))
    stop_blockers = (stop or {}).get("blockers", [])
    stop_blockers = stop_blockers if isinstance(stop_blockers, list) else []

    resume_allowed = bool((resume or {}).get("allowed", False))
    resume_blockers = (resume or {}).get("blockers", [])
    resume_blockers = resume_blockers if isinstance(resume_blockers, list) else []

    decision = str((decision_bundle or {}).get("decision", "") or "").strip() or None
    action = str((decision_bundle or {}).get("action", "") or "").strip() or None

    return {
        "pause_entries": pause_entries,
        "conclude": {"ok": concl_ok, "status": concl_status, "reasons": (conclude or {}).get("reasons", [])},
        "day0": {"ok": day0_ok, "blockers": [str(x) for x in day0_blockers if str(x).strip()], "returncode": (day0 or {}).get("_returncode", 0)},
        "stop": {"ok": stop_ok, "blockers": [str(x) for x in stop_blockers if str(x).strip()], "returncode": (stop or {}).get("_returncode", 0)},
        "resume": {"ok": (resume_allowed if pause_entries else None), "allowed": resume_allowed, "blockers": [str(x) for x in resume_blockers if str(x).strip()]},
        "decision_bundle": {"present": bool(decision_bundle), "decision": decision, "action": action},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oneclick_bundle")
    ap.add_argument("--output-dir", default="", help="覆盖 OUTPUT_DIR（默认读取环境变量）")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    ap.add_argument("--run-conclude", action=argparse.BooleanOptionalAction, default=False)
    ap.add_argument("--resume-policy", default="configs/oneclick_resume_policy.json")
    ap.add_argument("--timeout-sec", type=float, default=12.0)
    ap.add_argument("--include-repo-hash", action=argparse.BooleanOptionalAction, default=False)
    ap.add_argument("--ops-heartbeat", action=argparse.BooleanOptionalAction, default=None)
    args = ap.parse_args(argv)

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    now_ms = _now_ms()

    out_root = Path(out)
    out_dir_hint = _detect_output_dir_misuse(out_root)

    risk_events_path = out_root / "risk_events.jsonl"
    risk_rows = _read_jsonl_tail(risk_events_path, max_bytes=4 * 1024 * 1024)
    internal_24h = _internal_only_reduce_24h_summary(risk_rows, now_ms=now_ms)

    status = _run_json("tools/oneclick_status.py", ["--output-dir", out, "--format", "json"], output_dir=out, timeout_sec=args.timeout_sec)
    conclude_argv = ["--output-dir", out, "--format", "json"]
    if bool(args.run_conclude):
        conclude_argv.append("--run-conclude")
    else:
        conclude_argv.append("--no-run-conclude")
    conclude = _run_json("tools/oneclick_conclude.py", conclude_argv, output_dir=out, timeout_sec=args.timeout_sec)
    resume = _run_json(
        "tools/oneclick_resume.py",
        ["--output-dir", out, "--format", "json", "--policy", str(args.resume_policy)],
        output_dir=out,
        timeout_sec=args.timeout_sec,
    )
    day0 = _run_json(
        "tools/oneclick_day0.py",
        ["--output-dir", out, "--format", "json"],
        output_dir=out,
        timeout_sec=args.timeout_sec,
        allow_nonzero=True,
    )
    stop = _run_json(
        "tools/oneclick_stop.py",
        ["--output-dir", out, "--format", "json"],
        output_dir=out,
        timeout_sec=args.timeout_sec,
        allow_nonzero=True,
    )

    output_dir = Path(out)
    executor_events_path = output_dir / "executor_events.jsonl"
    executor_rows = _read_jsonl_tail(executor_events_path, max_bytes=4 * 1024 * 1024)
    conn_last = _latest_kind_fail_obj(executor_rows, kind="BINANCE_CONNECTIVITY") or _latest_kind_obj(executor_rows, kind="BINANCE_CONNECTIVITY")
    priv_last = _latest_kind_fail_obj(executor_rows, kind="BINANCE_PRIVATE_PROBE") or _latest_kind_obj(executor_rows, kind="BINANCE_PRIVATE_PROBE")
    conn_brief = _binance_connectivity_brief(conn_last)
    priv_brief = _binance_private_probe_brief(priv_last)
    if isinstance(status, dict):
        sev0 = status.get("evidence", {})
        if not isinstance(sev0, dict):
            sev0 = {}
            status["evidence"] = sev0
        sev0["binance_connectivity"] = {"path": _p(executor_events_path), "brief": conn_brief, **(conn_brief or {})} if conn_brief else {"path": _p(executor_events_path), "brief": None}
        sev0["binance_private_probe"] = {"path": _p(executor_events_path), "brief": priv_brief, **(priv_brief or {})} if priv_brief else {"path": _p(executor_events_path), "brief": None}

    reconciliation_report_path = output_dir / "reconciliation_report.jsonl"
    recon_last = _latest_jsonl_obj(reconciliation_report_path)
    recon_brief = _recon_brief(recon_last)
    decision_bundle_path = output_dir / "decision_bundle.json"
    decision_bundle = _read_json_file(decision_bundle_path) or {}
    decision_ts_ms = _to_int(decision_bundle.get("ts_ms", None))
    if decision_ts_ms is None and decision_bundle_path.exists():
        try:
            decision_ts_ms = int(decision_bundle_path.stat().st_mtime * 1000)
        except Exception:
            decision_ts_ms = None

    sev = status.get("evidence", {}) if isinstance(status.get("evidence", {}), dict) else {}
    health_ev = sev.get("healthcheck", {}) if isinstance(sev.get("healthcheck", {}), dict) else {}
    evidence = {
        "health_path": health_ev.get("path", None),
        "health_ts_ms": health_ev.get("ts_ms", None),
        "conclude_path": ((conclude.get("evidence") or {}).get("conclude_path") if isinstance(conclude.get("evidence"), dict) else None),
        "conclude_ts_ms": ((conclude.get("evidence") or {}).get("conclude_ts_ms") if isinstance(conclude.get("evidence"), dict) else None),
        "gate_report_path": ((conclude.get("evidence") or {}).get("gate_report_path") if isinstance(conclude.get("evidence"), dict) else None),
        "reconciliation_report_path": _p(reconciliation_report_path) if reconciliation_report_path.exists() else "",
        "decision_bundle_path": _p(decision_bundle_path) if decision_bundle_path.exists() else "",
        "decision_bundle_ts_ms": decision_ts_ms,
    }

    continuity_path = output_dir / "phase_e_continuity_report.json"
    continuity = _read_json_file(continuity_path) or {}
    continuity_ok = continuity.get("ok", None) if isinstance(continuity, dict) else None
    continuity_issues = []
    try:
        continuity_issues = [i.get("code") for i in (continuity.get("issues") or []) if isinstance(i, dict) and i.get("code")]
    except Exception:
        continuity_issues = []
    continuity_brief = {
        "path": _p(continuity_path) if continuity_path.exists() else "",
        "ok": continuity_ok,
        "issues": continuity_issues[:12],
        "ts_ms": _to_int(continuity.get("ts_ms", None)) if isinstance(continuity, dict) else None,
    }

    ops_heartbeat = _ops_heartbeat_check(out, timeout_sec=float(args.timeout_sec)) if _should_check_ops_heartbeat(output_dir, args.ops_heartbeat) else None
    repo_hash = _repo_hash_check(output_dir)
    if bool(args.include_repo_hash) and repo_hash is None:
        os.environ["ONECLICK_INCLUDE_REPO_HASH"] = "1"
        repo_hash = _repo_hash_check(output_dir)

    verdict, action, blockers_s = _derive_verdict_and_next(
        conclude=conclude, resume=resume, day0=day0, stop=stop, status=status, decision_bundle=decision_bundle
    )
    extra_blockers: list[str] = []
    if isinstance(out_dir_hint, dict):
        sug = str(out_dir_hint.get("suggested_output_dir", "") or "").strip()
        if sug:
            extra_blockers.append(f"output_dir_misuse:suggest={sug}")
    if isinstance(repo_hash, dict) and repo_hash.get("expected"):
        if repo_hash.get("match") is False:
            extra_blockers.append("repo_hash_mismatch")
    if isinstance(ops_heartbeat, dict) and ops_heartbeat.get("ok") is False:
        bs = ops_heartbeat.get("blockers", [])
        bs = bs if isinstance(bs, list) else []
        for b in bs[:6]:
            s = str(b or "").strip()
            if s:
                extra_blockers.append(f"ops_heartbeat:{s}")
        verdict, action = "NO_GO", "HOLD_BY_OPS_HEARTBEAT"

    if extra_blockers:
        if blockers_s == "none":
            blockers_s = ",".join(extra_blockers)
        else:
            blockers_s = blockers_s + "," + ",".join(extra_blockers)

    next_obj = _next_action_struct(action, continuity=continuity)
    next_line = str(next_obj.get("line", "") or "").strip() or "NEXT continue"
    payload = {
        "schema": "oneclick_bundle_v3",
        "ts_ms": now_ms,
        "verdict": verdict,
        "action": action,
        "next": next_obj,
        "blockers": [*_bundle_blockers(conclude=conclude, resume=resume, day0=day0, stop=stop, status=status), *extra_blockers],
        "internal_only_reduce_24h": {"path": _p(risk_events_path), **(internal_24h or {})},
        "requirements": _requirements(status, conclude, resume, day0, stop, decision_bundle),
        "status": status,
        "conclude": conclude,
        "day0": day0,
        "stop": stop,
        "decision_bundle": decision_bundle,
        "reconciliation_last": recon_brief,
        "resume_check": resume,
        "ops_heartbeat": (ops_heartbeat or {}),
        "repo_hash": repo_hash,
        "output_dir_hint": out_dir_hint,
        "evidence": evidence,
        "continuity": continuity_brief,
        "advice": _derive_advice(status, conclude, resume),
    }

    try:
        if str(args.format) == "json":
            sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            return 0

        sys.stdout.write(f"{verdict} action={action} blockers={blockers_s}\n")
        concl_path = evidence.get("decision_bundle_path") or evidence.get("conclude_path") or ""
        concl_ts = evidence.get("decision_bundle_ts_ms") if evidence.get("decision_bundle_ts_ms") is not None else evidence.get("conclude_ts_ms")
        sys.stdout.write(f"EVIDENCE conclude={concl_path} ts_ms={concl_ts} gate_report={evidence.get('gate_report_path')}\n")
        sys.stdout.write(
            f"INTERNAL24H total={int((internal_24h or {}).get('total', 0) or 0)} counts={_nonzero_items((internal_24h or {}).get('counts', {}))} latest_ts={_nonzero_items((internal_24h or {}).get('latest_ts', {}))}\n"
        )
        if continuity_path.exists():
            sys.stdout.write(f"CONTINUITY ok={continuity_brief.get('ok')} issues={continuity_brief.get('issues')}\n")
        sys.stdout.write(next_line + "\n")
        return 0
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
