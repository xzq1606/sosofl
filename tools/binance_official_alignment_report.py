import argparse
import hashlib
import json
import os
import time
import urllib.request
from pathlib import Path


URLS = {
    "usdm_general_info": "https://developers.binance.com/docs/derivatives/usds-margined-futures/general-info",
    "futures_docs_legacy": "https://binance-docs.github.io/apidocs/futures/en/",
    "derivatives_change_log": "https://developers.binance.com/docs/derivatives/change-log",
    "futures_api_updates_example": "https://www.binance.com/en/support/announcement/binance-futures-api-updates-2024-10-30-37f316ef883f4f739ba2cc821a3002fb",
    "api_updates_category": "https://www.binance.com/en-IN/support/announcement/api-updates?c=51&navId=51",
    "connector_releases": "https://github.com/binance/binance-futures-connector-python/releases",
    "connector_changelog_raw": "https://raw.githubusercontent.com/binance/binance-futures-connector-python/main/CHANGELOG.md",
}


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _read_url(url: str, timeout_sec: float) -> tuple[bool, dict]:
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "User-Agent": "quant-sosofl-official-alignment/1.0",
            "Accept": "*/*",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            body = resp.read()
            headers = dict(resp.headers.items()) if resp.headers is not None else {}
            return True, {
                "url": url,
                "status": int(getattr(resp, "status", 200) or 200),
                "content_type": str(headers.get("Content-Type", "") or "").strip() or None,
                "etag": str(headers.get("ETag", "") or "").strip() or None,
                "last_modified": str(headers.get("Last-Modified", "") or "").strip() or None,
                "len": len(body),
                "sha256": _sha256_bytes(body),
            }
    except Exception as e:
        return False, {"url": url, "error": str(e)[:300]}


def report(output_dir: str, *, timeout_sec: float = 10.0) -> dict:
    out_root = Path(str(output_dir or "reports")).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    now_ms = _utc_ms()

    results: dict[str, dict] = {}
    ok_all = True
    for key, url in URLS.items():
        ok, item = _read_url(url, timeout_sec=timeout_sec)
        item["key"] = key
        item["ok"] = bool(ok)
        results[key] = item
        if not ok:
            ok_all = False

    payload = {
        "ts_ms": now_ms,
        "ok": bool(ok_all),
        "output_dir": out_root.as_posix(),
        "kind": "BINANCE_OFFICIAL_ALIGNMENT_REPORT",
        "urls": URLS,
        "results": results,
    }
    return payload


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--timeout-sec", type=float, default=10.0)
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    payload = report(output_dir, timeout_sec=float(args.timeout_sec))
    if args.write:
        out_root = Path(output_dir).resolve()
        path = out_root / "official_alignment_report.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        d = out_root / "official_alignment"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"official_alignment_report_{payload['ts_ms']}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if payload.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())

