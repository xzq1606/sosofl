import argparse
import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path


def _utc_ms() -> int:
    return int(datetime.now(tz=timezone.utc).timestamp() * 1000)


def _default_base_dir() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir()) / "acceptance_runs"
    except Exception:
        output_dir = os.environ.get("OUTPUT_DIR", "reports")
        return Path(output_dir) / "acceptance_runs"


def _state_path() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir()) / "acceptance_state.json"
    except Exception:
        output_dir = os.environ.get("OUTPUT_DIR", "reports")
        return Path(output_dir) / "acceptance_state.json"


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _new_run_id() -> str:
    stamp = datetime.now(tz=timezone.utc).strftime("%Y%m%d_%H%M%S")
    rnd = uuid.uuid4().hex[:8]
    return f"{stamp}_{rnd}"


def _run_dir(run_id: str) -> Path:
    return _default_base_dir() / run_id


def _env_snapshot() -> dict:
    def _get(name: str) -> str | None:
        v = str(os.environ.get(name, "") or "").strip()
        return v if v else None

    return {
        "output_dir": _get("OUTPUT_DIR") or "reports",
        "acceptance_profile": _get("ACCEPTANCE_PROFILE"),
        "executor_mode": _get("EXECUTOR_MODE") or _get("EXECUTION_MODE"),
        "binance_testnet": _get("BINANCE_TESTNET"),
        "risk_policy_path": _get("RISK_POLICY_PATH") or "configs/risk_policy.json",
    }


def _risk_policy_snapshot() -> dict | None:
    try:
        path = str(os.environ.get("RISK_POLICY_PATH", "configs/risk_policy.json") or "configs/risk_policy.json").strip()
        p = Path(path)
        if not p.exists():
            return {"path": path, "exists": False}
        b = p.read_bytes()
        h = hashlib.sha256(b).hexdigest()
        try:
            obj = json.loads(b.decode("utf-8", errors="ignore"))
        except Exception:
            obj = None
        limits = {}
        if isinstance(obj, dict) and isinstance(obj.get("limits", {}), dict):
            limits = obj.get("limits", {}) or {}
        return {"path": path, "exists": True, "sha256": h, "limits": limits}
    except Exception:
        return None


def start_run(profile: str = "", note: str = "", force_new: bool = False) -> str:
    now = _utc_ms()
    state_p = _state_path()
    state = _load_json(state_p)
    cur = str(state.get("current_run_id") or "").strip()
    ended = bool(state.get("ended", False))
    if cur and not ended and not force_new:
        changed = False
        if profile:
            if str(state.get("profile") or "").strip() != str(profile).strip():
                state["profile"] = profile
                changed = True
        if changed:
            state["ts_ms"] = now
            _write_json(state_p, state)
            try:
                meta_p = _run_dir(cur) / "acceptance_run.json"
                meta = _load_json(meta_p)
                if isinstance(meta, dict):
                    if profile:
                        meta["profile"] = profile
                    if note:
                        meta["note"] = note
                    meta["env"] = _env_snapshot()
                    meta["risk_policy"] = _risk_policy_snapshot()
                    _write_json(meta_p, meta)
            except Exception:
                pass
        return cur
    run_id = _new_run_id()
    base = _run_dir(run_id)
    base.mkdir(parents=True, exist_ok=True)
    meta = {
        "run_id": run_id,
        "ts_ms_start": now,
        "ts_ms_end": None,
        "profile": profile or None,
        "note": note or None,
        "status": "RUNNING",
        "env": _env_snapshot(),
        "risk_policy": _risk_policy_snapshot(),
    }
    _write_json(base / "acceptance_run.json", meta)
    state = {
        "ts_ms": now,
        "current_run_id": run_id,
        "profile": profile or None,
        "ended": False,
    }
    _write_json(state_p, state)
    return run_id


def get_current_run_id() -> str:
    state = _load_json(_state_path())
    cur = str(state.get("current_run_id") or "").strip()
    ended = bool(state.get("ended", False))
    if cur and not ended:
        return cur
    return start_run(profile=str(state.get("profile") or "").strip(), force_new=True)


def end_run(status: str = "ENDED", note: str = "") -> str:
    now = _utc_ms()
    run_id = get_current_run_id()
    base = _run_dir(run_id)
    meta_p = base / "acceptance_run.json"
    meta = _load_json(meta_p)
    meta["ts_ms_end"] = now
    meta["status"] = status
    if note:
        meta["note"] = note
    _write_json(meta_p, meta)
    state_p = _state_path()
    state = _load_json(state_p)
    state["ts_ms"] = now
    state["ended"] = True
    _write_json(state_p, state)
    return run_id


def append_event(kind: str, note: str | None = None, status: str | None = None, **extra):
    run_id = get_current_run_id()
    now = _utc_ms()
    base = _run_dir(run_id)
    base.mkdir(parents=True, exist_ok=True)
    payload = {"ts_ms": now, "run_id": run_id, "kind": kind, "note": note, "status": status}
    payload.update(extra)
    with (base / "acceptance_events.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    try:
        output_dir = os.environ.get("OUTPUT_DIR", "reports")
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        with (Path(output_dir) / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_start = sub.add_parser("start")
    p_start.add_argument("--profile", default="")
    p_start.add_argument("--note", default="")
    p_start.add_argument("--force-new", action="store_true")

    sub.add_parser("get")

    p_end = sub.add_parser("end")
    p_end.add_argument("--status", default="ENDED")
    p_end.add_argument("--note", default="")

    p_event = sub.add_parser("event")
    p_event.add_argument("kind")
    p_event.add_argument("--note", default=None)
    p_event.add_argument("--status", default=None)
    p_event.add_argument("--json", default="")

    args = ap.parse_args()
    if args.cmd == "start":
        rid = start_run(profile=args.profile, note=args.note, force_new=bool(args.force_new))
        print(rid)
        return
    if args.cmd == "get":
        print(get_current_run_id())
        return
    if args.cmd == "end":
        print(end_run(status=args.status, note=args.note))
        return
    if args.cmd == "event":
        extra = {}
        if args.json:
            try:
                obj = json.loads(args.json)
                if isinstance(obj, dict):
                    extra = obj
            except Exception:
                extra = {}
        append_event(args.kind, note=args.note, status=args.status, **extra)
        return


if __name__ == "__main__":
    main()
