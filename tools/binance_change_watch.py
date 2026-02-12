import argparse
import hashlib
import json
import os
import time
import urllib.request
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _slug(s: str) -> str:
    out = []
    for ch in (s or "").strip():
        if ch.isalnum():
            out.append(ch.lower())
        else:
            out.append("_")
    t = "".join(out).strip("_")
    while "__" in t:
        t = t.replace("__", "_")
    return t[:120] or "src"


def _sha256_hex(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _atomic_write_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _atomic_write_json(path: Path, obj: dict):
    _atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def _append_alert(kind: str, note: str | None = None, **extra):
    try:
        try:
            from tools.runtime_env import get_output_dir

            output_dir = get_output_dir()
        except Exception:
            output_dir = os.environ.get("OUTPUT_DIR", "reports").strip() or "reports"
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        run_id = None
        try:
            from tools.acceptance_run_registry import get_current_run_id

            run_id = get_current_run_id()
        except Exception:
            run_id = None
        payload = {"ts_ms": _utc_ms(), "run_id": run_id, "kind": kind, "note": note}
        payload.update(extra)
        with (Path(output_dir) / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _fetch(url: str, timeout_sec: float, max_bytes: int) -> tuple[bool, dict]:
    headers = {
        "User-Agent": "QuantSoSoFlChangeWatch/1.0 (+https://example.invalid)",
        "Accept": "text/html,application/json,text/plain,*/*",
    }
    req = urllib.request.Request(url, headers=headers, method="GET")
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=float(timeout_sec)) as resp:
            raw = resp.read(max_bytes + 1)
            truncated = len(raw) > max_bytes
            if truncated:
                raw = raw[:max_bytes]
            ct = str(resp.headers.get("Content-Type", "") or "")
            code = int(getattr(resp, "status", 200) or 200)
            return True, {
                "url": url,
                "ok": True,
                "http_status": code,
                "content_type": ct,
                "bytes": len(raw),
                "truncated": bool(truncated),
                "ms": int((time.time() - t0) * 1000),
                "sha256": _sha256_hex(raw),
                "body": raw.decode("utf-8", errors="ignore"),
            }
    except Exception as e:
        return False, {
            "url": url,
            "ok": False,
            "error": str(e),
            "ms": int((time.time() - t0) * 1000),
        }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--timeout-sec", type=float, default=10.0)
    ap.add_argument("--max-bytes", type=int, default=2_000_000)
    ap.add_argument("--fail-on-change", action="store_true")
    ap.add_argument("--require-all", action="store_true")
    args = ap.parse_args()

    try:
        from tools.runtime_env import get_output_dir

        output_dir = args.output_dir or get_output_dir()
    except Exception:
        output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports").strip() or "reports"

    out_root = Path(output_dir) / "binance_change_watch"
    state_path = out_root / "state.json"
    snap_dir = out_root / "snapshots"

    sources = [
        ("usd_m_futures_general_info", "https://developers.binance.com/docs/derivatives/usds-margined-futures/general-info"),
        ("derivatives_change_log", "https://developers.binance.com/docs/derivatives/change-log"),
        ("futures_api_updates_example", "https://www.binance.com/en/support/announcement/binance-futures-api-updates-2024-10-30-37f316ef883f4f739ba2cc821a3002fb"),
        ("api_updates_category", "https://www.binance.com/en-IN/support/announcement/api-updates?c=51&navId=51"),
        ("connector_releases", "https://github.com/binance/binance-futures-connector-python/releases"),
        ("connector_changelog_raw", "https://raw.githubusercontent.com/binance/binance-futures-connector-python/main/CHANGELOG.md"),
    ]

    prev = _read_json(state_path)
    prev_hashes = prev.get("hashes", {}) if isinstance(prev.get("hashes", {}), dict) else {}

    results = []
    changed = []
    any_error = False
    for name, url in sources:
        ok, res = _fetch(url, timeout_sec=float(args.timeout_sec), max_bytes=int(args.max_bytes))
        if not ok:
            any_error = True
            results.append({"name": name, **res})
            continue
        sha = str(res.get("sha256") or "")
        old = str(prev_hashes.get(name, "") or "")
        is_changed = bool(old and sha and sha != old)
        results.append({"name": name, **{k: v for k, v in res.items() if k != "body"}, "changed": is_changed, "prev_sha256": old or None})
        if res.get("body") is not None:
            snap_dir.mkdir(parents=True, exist_ok=True)
            _atomic_write_text(snap_dir / f"{_slug(name)}.txt", str(res.get("body") or ""))
        if is_changed:
            changed.append({"name": name, "url": url, "prev_sha256": old, "sha256": sha})

    cur_hashes = {}
    for r in results:
        if r.get("ok") and r.get("sha256"):
            cur_hashes[str(r.get("name"))] = str(r.get("sha256"))

    report = {
        "ts_ms": _utc_ms(),
        "kind": "BINANCE_CHANGE_WATCH",
        "output_dir": str(output_dir).replace("\\", "/"),
        "ok": (not any_error) if bool(args.require_all) else True,
        "any_error": any_error,
        "changed": bool(changed),
        "changed_items": changed,
        "results": results,
        "sources": [{"name": n, "url": u} for n, u in sources],
    }
    _atomic_write_json(out_root / "report.json", report)
    _atomic_write_json(state_path, {"ts_ms": report["ts_ms"], "hashes": cur_hashes})

    if any_error:
        _append_alert("binance_change_watch_fetch_error", note="one_or_more_sources_failed", changed=bool(changed))
    if changed:
        _append_alert("binance_change_watch_changed", note="source_changed", changed_items=changed)

    print(json.dumps(report, ensure_ascii=False))
    if changed and bool(args.fail_on_change):
        raise SystemExit(2)
    if any_error and bool(args.require_all):
        raise SystemExit(3)
    raise SystemExit(0)


if __name__ == "__main__":
    main()

