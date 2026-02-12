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


def _age_sec(ts_ms: int | None) -> int | None:
    if not ts_ms:
        return None
    try:
        ts = int(ts_ms)
    except Exception:
        return None
    if ts <= 0:
        return None
    return int(max(0, (_now_ms() - ts) // 1000))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--max-age-sec", type=int, default=6 * 3600)
    ap.add_argument("--allow-missing", action="store_true")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out = Path(output_dir).resolve()
    rep = _read_json(out / "official_alignment_report.json")

    if not rep:
        payload = {
            "ts_ms": _now_ms(),
            "ok": bool(args.allow_missing),
            "missing": True,
            "output_dir": out.as_posix(),
            "reasons": ["missing_official_alignment_report"],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if bool(args.allow_missing) else 2

    ts_ms = rep.get("ts_ms")
    age = _age_sec(ts_ms)
    changed = rep.get("changed_keys_vs_acked", [])
    canary_ok = rep.get("canary_ok", None)
    reasons: list[str] = []

    if isinstance(changed, list) and changed:
        reasons.append("changed_keys_vs_acked_nonempty")

    if canary_ok is False:
        reasons.append("signed_canary_failed")

    try:
        max_age = int(args.max_age_sec)
    except Exception:
        max_age = 0
    if max_age > 0 and age is not None and age > max_age:
        reasons.append(f"report_stale age_sec={age} max_age_sec={max_age}")

    ok = not reasons
    payload = {
        "ts_ms": _now_ms(),
        "ok": bool(ok),
        "output_dir": out.as_posix(),
        "report_ts_ms": ts_ms,
        "report_age_sec": age,
        "changed_keys_vs_acked": changed if isinstance(changed, list) else None,
        "canary_ok": canary_ok,
        "reasons": reasons,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())

