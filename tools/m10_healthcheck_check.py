import argparse
import json
import os
import sys
from pathlib import Path


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--require-connectivity", action="store_true")
    ap.add_argument("--require-time-skew-field", action="store_true")
    ap.add_argument("--require-time-skew-numeric", action="store_true")
    ap.add_argument("--max-abs-skew-ms", type=int, default=None)
    ap.add_argument("--require-private-api-probe-ok", action="store_true")
    args = ap.parse_args()

    output_dir = args.output_dir or os.environ.get("OUTPUT_DIR", "reports")
    health = _load_json(Path(output_dir) / "healthcheck.json")
    if not health:
        raise SystemExit(f"M10 NO-GO: missing healthcheck.json in {output_dir}")

    if "policy_hash" not in health:
        raise SystemExit("M10 NO-GO: missing policy_hash")
    if "pause_entries" not in health:
        raise SystemExit("M10 NO-GO: missing pause_entries")

    if args.require_connectivity:
        conn = health.get("connectivity", None)
        if not isinstance(conn, dict):
            raise SystemExit("M10 NO-GO: missing connectivity object in healthcheck")
        if "ok" not in conn:
            raise SystemExit("M10 NO-GO: connectivity missing ok")
        if "results" not in conn:
            raise SystemExit("M10 NO-GO: connectivity missing results")

    if args.require_time_skew_field:
        t = health.get("time", None)
        if not isinstance(t, dict):
            raise SystemExit("M10 NO-GO: missing time object in healthcheck")
        if "exchange_skew_ms" not in t:
            raise SystemExit("M10 NO-GO: time missing exchange_skew_ms")
        if args.require_time_skew_numeric:
            v = t.get("exchange_skew_ms", None)
            if v is None:
                raise SystemExit("M10 NO-GO: exchange_skew_ms is null")
            try:
                skew = int(float(v))
            except Exception:
                raise SystemExit("M10 NO-GO: exchange_skew_ms not numeric")
            if args.max_abs_skew_ms is not None and abs(int(skew)) > int(args.max_abs_skew_ms):
                raise SystemExit(f"M10 NO-GO: exchange_skew_ms too large: {skew} > {int(args.max_abs_skew_ms)}")

    if args.require_private_api_probe_ok:
        api = health.get("api", None)
        if not isinstance(api, dict):
            raise SystemExit("M10 NO-GO: missing api object in healthcheck")
        probe = api.get("probe", None)
        if not isinstance(probe, dict):
            raise SystemExit("M10 NO-GO: missing api.probe object in healthcheck")
        if not bool(probe.get("ok", False)):
            err = str(probe.get("error", "") or "").strip()
            if not err:
                err = str(probe.get("stdout", "") or "").strip()
            if not err:
                err = "api_probe_not_ok"
            if len(err) > 600:
                err = err[:600] + "…"
            raise SystemExit(f"M10 NO-GO: private api probe failed: {err}")

    mode = str(health.get("mode", "") or "").upper()
    pause_entries = bool(health.get("pause_entries", False))
    if mode == "LIVE" and (not pause_entries):
        conn = health.get("connectivity", {}) if isinstance(health.get("connectivity", {}), dict) else {}
        if _is_yes(os.environ.get("M10_EXPECT_ONLY_REDUCE_ON_CONN_FAIL")) and conn and (not bool(conn.get("ok", True))):
            raise SystemExit("M10 NO-GO: LIVE connectivity failed but pause_entries is false")

    print("M10_HEALTHCHECK PASS")


if __name__ == "__main__":
    main()
