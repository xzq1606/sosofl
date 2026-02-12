import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _is_yes(v: str | None) -> bool:
    return str(v or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _to_int(v: object, default: int) -> int:
    try:
        return int(str(v).strip())
    except Exception:
        return int(default)


def _get_int_env(key: str, default: int) -> int:
    return _to_int(os.environ.get(key, default), default)


def _decide_only_reduce(
    *,
    state: dict,
    changed: list[str],
    canary_ok: bool | None,
    enforce_only_reduce: bool,
) -> tuple[dict, dict]:
    pause_on_change = _is_yes(os.environ.get("OFFICIAL_ALIGN_PAUSE_ON_CHANGE"))
    pause_on_canary = not _is_yes(os.environ.get("OFFICIAL_ALIGN_DISABLE_CANARY_PAUSE"))
    canary_fail_cap = max(1, _get_int_env("OFFICIAL_ALIGN_CANARY_FAILS_FOR_ONLY_REDUCE", 2))
    change_cap = max(1, _get_int_env("OFFICIAL_ALIGN_CHANGE_RUNS_FOR_ONLY_REDUCE", 2))

    consec_canary_fail = _to_int(state.get("consecutive_canary_failures", 0), 0)
    consec_changed = _to_int(state.get("consecutive_changed_runs", 0), 0)

    if canary_ok is False:
        consec_canary_fail += 1
    elif canary_ok is True:
        consec_canary_fail = 0

    if bool(changed):
        consec_changed += 1
    else:
        consec_changed = 0

    reasons: list[str] = []
    should_pause = False

    if pause_on_canary and canary_ok is False and consec_canary_fail >= canary_fail_cap:
        should_pause = True
        reasons.append(f"signed_canary_failed_consecutive={consec_canary_fail} cap={canary_fail_cap}")
    if pause_on_change and bool(changed) and consec_changed >= change_cap:
        should_pause = True
        reasons.append(f"official_changed_consecutive={consec_changed} cap={change_cap}")

    new_state = dict(state)
    new_state["consecutive_canary_failures"] = int(consec_canary_fail)
    new_state["consecutive_changed_runs"] = int(consec_changed)

    decision = {
        "enforce_only_reduce": bool(enforce_only_reduce),
        "pause_on_change": bool(pause_on_change),
        "pause_on_canary": bool(pause_on_canary),
        "thresholds": {"canary_fail_consecutive_cap": int(canary_fail_cap), "changed_consecutive_cap": int(change_cap)},
        "counters": {"consecutive_canary_failures": int(consec_canary_fail), "consecutive_changed_runs": int(consec_changed)},
        "should_pause_entries": bool(enforce_only_reduce and should_pause),
        "reasons": reasons,
    }
    return new_state, decision


def _append_alert(output_dir: str, kind: str, status: str, note: str | None = None, **extra) -> None:
    try:
        out = Path(str(output_dir or "reports")).resolve()
        out.mkdir(parents=True, exist_ok=True)
        payload = {"ts_ms": _utc_ms(), "kind": kind, "status": status, "note": note}
        payload.update(extra)
        with (out / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _state_root(output_dir: str) -> Path:
    try:
        from tools.runtime_env import get_state_dir

        return Path(get_state_dir())
    except Exception:
        return Path(str(output_dir or "reports")).resolve()


DEFAULT_ENFORCE_KEYS = {
    "usdm_general_info",
    "derivatives_change_log",
    "connector_changelog_raw",
    "futures_docs_legacy",
}


def _compute_hashes(rep: dict, *, include_keys: set[str] | None = None) -> dict[str, str]:
    out: dict[str, str] = {}
    allow = include_keys if include_keys else None
    results = rep.get("results", {}) if isinstance(rep.get("results", {}), dict) else {}
    for k, item in results.items():
        kk = str(k)
        if allow is not None and kk not in allow:
            continue
        if not isinstance(item, dict):
            continue
        sha = str(item.get("sha256", "") or "").strip()
        ok = bool(item.get("ok", False))
        if ok and sha:
            out[kk] = sha
    return out


def _compute_changes(acked: dict[str, str], now_hashes: dict[str, str]) -> list[str]:
    changed: list[str] = []
    for k, sha in now_hashes.items():
        prev = str(acked.get(k, "") or "").strip()
        if prev and prev != sha:
            changed.append(k)
        if not prev:
            changed.append(k)
    return sorted(set(changed))


def _run_signed_canary(output_dir: str) -> tuple[bool, dict]:
    exe = sys.executable
    testnet = _is_yes(os.environ.get("BINANCE_TESTNET"))
    out_dir = str(Path(output_dir).resolve() / "canary")
    argv = [exe, "-m", "tools.binance_umfutures_signed_canary", "--output-dir", out_dir]
    if testnet:
        argv.append("--testnet")
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30)
        raw = (p.stdout or "").strip()
        if not raw:
            return False, {"ok": False, "error": "canary_empty_output", "returncode": int(p.returncode or 0)}
        try:
            payload = json.loads(raw)
        except Exception:
            return False, {"ok": False, "error": "canary_invalid_json", "returncode": int(p.returncode or 0), "raw_head": raw[:800]}
        ok = bool(payload.get("ok")) and int(p.returncode or 0) == 0
        if isinstance(payload, dict) and "returncode" not in payload:
            payload["returncode"] = int(p.returncode or 0)
        return ok, payload if isinstance(payload, dict) else {"raw_head": raw[:800], "returncode": int(p.returncode or 0)}
    except Exception as e:
        return False, {"error": str(e)[:300]}


def _pause_entries(output_dir: str, on: bool) -> tuple[bool, str]:
    exe = sys.executable
    argv = [exe, "-m", "tools.ops_pause", "on" if on else "off"]
    try:
        env = dict(os.environ)
        env["OUTPUT_DIR"] = str(output_dir)
        env["OPS_PAUSE_REASON"] = "official_alignment" if on else "official_alignment_resume"
        p = subprocess.run(argv, capture_output=True, text=True, timeout=30, env=env)
        ok = int(p.returncode or 0) == 0
        out = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
        return ok, out[-500:]
    except Exception as e:
        return False, str(e)[:300]


def _should_auto_resume_on_ack(state: dict, *, canary_ok: bool | None) -> bool:
    if canary_ok is False:
        return False
    marker = state.get("paused_by_official_alignment", False)
    ts = state.get("paused_by_official_alignment_ts_ms", None)
    if not bool(marker) or ts is None:
        return False
    return True



def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--enforce-only-reduce", action="store_true")
    ap.add_argument("--ack", action="store_true")
    ap.add_argument("--resume-on-ack", action="store_true")
    ap.add_argument("--skip-canary", action="store_true")
    ap.add_argument("--timeout-sec", type=float, default=10.0)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    state_root = _state_root(output_dir)
    state_path = state_root / "binance_official_alignment_state.json"
    state = _load_json(state_path)

    try:
        from tools.binance_official_alignment_report import report as build_report
    except Exception:
        from binance_official_alignment_report import report as build_report

    rep = build_report(output_dir, timeout_sec=float(args.timeout_sec))
    enforce_keys = set(DEFAULT_ENFORCE_KEYS)
    raw_keys = str(os.environ.get("OFFICIAL_ALIGN_ENFORCE_KEYS", "") or "").strip()
    if raw_keys:
        enforce_keys = {s.strip() for s in raw_keys.split(",") if s.strip()}
    now_hashes = _compute_hashes(rep, include_keys=enforce_keys)

    acked = state.get("acked", {}) if isinstance(state.get("acked", {}), dict) else {}
    if not acked:
        acked = dict(now_hashes)
    changed = _compute_changes(acked, now_hashes)

    canary_ok = None
    canary = None
    if not bool(args.skip_canary):
        canary_ok, canary = _run_signed_canary(output_dir)

    enforce = bool(args.enforce_only_reduce or _is_yes(os.environ.get("OFFICIAL_ALIGN_ENFORCE_ONLY_REDUCE")))
    state, decision = _decide_only_reduce(state=state, changed=changed, canary_ok=canary_ok, enforce_only_reduce=enforce)
    reasons: list[str] = list(decision.get("reasons", []) if isinstance(decision.get("reasons", []), list) else [])
    should_pause = bool(decision.get("should_pause_entries", False))

    paused = None
    pause_detail = None
    if should_pause:
        okp, detail = _pause_entries(output_dir, on=True)
        paused = bool(okp)
        pause_detail = detail
        if paused:
            state["paused_by_official_alignment"] = True
            state["paused_by_official_alignment_ts_ms"] = _utc_ms()
            state["paused_by_official_alignment_output_dir"] = str(Path(output_dir).resolve())
            state["paused_by_official_alignment_reasons"] = list(reasons)
            state["paused_by_official_alignment_changed_keys"] = list(changed[:50])
        _append_alert(output_dir, "official_alignment_enforced_only_reduce", "FAIL", ",".join(reasons), changed=changed[:20])
    elif changed:
        _append_alert(output_dir, "official_alignment_changed", "WARN", "needs_review", changed=changed[:20])
    elif canary_ok is False:
        _append_alert(output_dir, "official_alignment_canary_failed", "WARN", "signed_canary_failed")

    state["ts_ms"] = _utc_ms()
    state["last_seen"] = now_hashes
    state["decision"] = decision
    if paused is not None:
        state["pause_attempted"] = bool(True)
        state["pause_ok"] = bool(paused)
        state["pause_detail"] = str(pause_detail or "")[-800:] if pause_detail is not None else None
    else:
        state["pause_attempted"] = bool(False)
    if bool(args.ack):
        state["acked"] = now_hashes
        state["ack_ts_ms"] = _utc_ms()
        resume = bool(args.resume_on_ack or _is_yes(os.environ.get("OFFICIAL_ALIGN_RESUME_ON_ACK")))
        if resume and _should_auto_resume_on_ack(state, canary_ok=canary_ok):
            okr, detail = _pause_entries(output_dir, on=False)
            state["resumed_on_ack_ts_ms"] = _utc_ms()
            state["resumed_on_ack_ok"] = bool(okr)
            state["resumed_on_ack_detail"] = detail
            if okr:
                state.pop("paused_by_official_alignment", None)
                state.pop("paused_by_official_alignment_ts_ms", None)
                state.pop("paused_by_official_alignment_output_dir", None)
                state.pop("paused_by_official_alignment_reasons", None)
                state.pop("paused_by_official_alignment_changed_keys", None)
    elif "acked" not in state:
        state["acked"] = acked
    _write_json(state_path, state)
    try:
        _write_json(Path(output_dir).resolve() / "binance_official_alignment_state.json", state)
    except Exception:
        pass

    payload = {
        "ts_ms": _utc_ms(),
        "ok": True,
        "output_dir": str(Path(output_dir).resolve()),
        "state_dir": state_root.as_posix(),
        "changed_keys_vs_acked": changed,
        "enforce_only_reduce": bool(enforce),
        "only_reduce_triggered": bool(should_pause and paused),
        "reasons": reasons,
        "decision": decision,
        "canary_ok": canary_ok,
        "canary": canary,
        "report": rep,
    }
    Path(output_dir).resolve().mkdir(parents=True, exist_ok=True)
    (Path(output_dir).resolve() / "official_alignment_report.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
