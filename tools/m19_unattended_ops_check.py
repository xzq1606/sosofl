import argparse
import json
import os
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}

def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _to_int(x, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return default


def _age_sec(ts_ms: int, now_ms: int) -> int | None:
    if ts_ms <= 0:
        return None
    return int(max(0, (int(now_ms) - int(ts_ms)) // 1000))


def _check_state(path: Path, now_ms: int, max_age_sec: int) -> tuple[bool, dict]:
    st = _read_json(path)
    ts = _to_int(st.get("ts_ms", 0), 0)
    age = _age_sec(ts, now_ms) if ts > 0 else None
    ok = bool(age is not None and int(age) <= int(max_age_sec))
    return ok, {"path": path.as_posix(), "present": path.exists(), "ts_ms": ts if ts > 0 else None, "age_sec": age}

def _state_dir(output_dir: str) -> Path:
    try:
        from tools.runtime_env import get_state_dir

        return Path(get_state_dir())
    except Exception:
        return Path(str(output_dir or "reports"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--max-age-sec", type=int, default=900)
    ap.add_argument("--write-alert", action=argparse.BooleanOptionalAction, default=False)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    out = Path(output_dir)
    now_ms = _now_ms()
    max_age_sec = max(1, int(args.max_age_sec))

    st_dir = _state_dir(output_dir)
    auto_path = st_dir / "auto_remediate_state.json"
    notify_path = st_dir / "telegram_notifier_state.json"

    ok_auto, auto_info = _check_state(auto_path, now_ms=now_ms, max_age_sec=max_age_sec)
    ok_notify, notify_info = _check_state(notify_path, now_ms=now_ms, max_age_sec=max_age_sec)
    if not ok_auto:
        ok_auto2, auto_info2 = _check_state(out / "auto_remediate_state.json", now_ms=now_ms, max_age_sec=max_age_sec)
        if ok_auto2:
            ok_auto, auto_info = ok_auto2, auto_info2
    if not ok_notify:
        ok_notify2, notify_info2 = _check_state(out / "telegram_notifier_state.json", now_ms=now_ms, max_age_sec=max_age_sec)
        if ok_notify2:
            ok_notify, notify_info = ok_notify2, notify_info2

    blockers: list[str] = []
    if not ok_auto:
        blockers.append("auto_remediate_state_stale_or_missing")
    if not ok_notify:
        blockers.append("telegram_notifier_state_stale_or_missing")

    report = {
        "ts_ms": now_ms,
        "ok": bool(not blockers),
        "output_dir": out.as_posix(),
        "state_dir": st_dir.as_posix(),
        "max_age_sec": int(max_age_sec),
        "blockers": blockers,
        "auto_remediate": auto_info,
        "notifier": notify_info,
    }
    if bool(args.write_alert) and blockers:
        _append_jsonl(
            out / "alerts.jsonl",
            {
                "ts_ms": now_ms,
                "kind": "unattended_ops_heartbeat",
                "severity": "CRITICAL",
                "status": "FAIL",
                "note": "unattended_ops_check_failed",
                "blockers": blockers,
                "report": {"max_age_sec": int(max_age_sec), "state_dir": st_dir.as_posix()},
            },
        )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
