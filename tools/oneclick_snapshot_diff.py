from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def _p(path: Path) -> str:
    try:
        return str(path.resolve()).replace("\\", "/")
    except Exception:
        return str(path).replace("\\", "/")


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore") or "{}")
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def _pick_latest_two(snapshot_root: Path) -> tuple[Path | None, Path | None]:
    if not snapshot_root.exists() or not snapshot_root.is_dir():
        return None, None
    dirs = [p for p in snapshot_root.iterdir() if p.is_dir()]

    def key(p: Path):
        try:
            head = p.name.split("_", 1)[0]
            return int(head)
        except Exception:
            return 0

    dirs.sort(key=key, reverse=True)
    if len(dirs) >= 2:
        return dirs[1], dirs[0]
    if len(dirs) == 1:
        return None, dirs[0]
    return None, None


def _nonzero_deltas(a: dict, b: dict) -> dict:
    out: dict[str, int] = {}
    keys = set((a or {}).keys()) | set((b or {}).keys())
    for k in sorted(keys):
        try:
            av = int((a or {}).get(k, 0) or 0)
            bv = int((b or {}).get(k, 0) or 0)
        except Exception:
            continue
        d = int(bv - av)
        if d != 0:
            out[str(k)] = d
    return out


def _ts_delta(a: dict, b: dict) -> dict:
    out: dict[str, int] = {}
    keys = set((a or {}).keys()) | set((b or {}).keys())
    for k in sorted(keys):
        try:
            av = int((a or {}).get(k, 0) or 0)
            bv = int((b or {}).get(k, 0) or 0)
        except Exception:
            continue
        if av != bv:
            out[str(k)] = int(bv)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oneclick_snapshot_diff")
    ap.add_argument("--output-dir", default="", help="默认从 OUTPUT_DIR 读取 snapshots")
    ap.add_argument("--a", default="", help="快照目录 A（较早）")
    ap.add_argument("--b", default="", help="快照目录 B（较新）")
    args = ap.parse_args(argv)

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    out_root = Path(out)
    snap_root = out_root / "snapshots"
    a_dir = Path(str(args.a)).resolve() if str(args.a or "").strip() else None
    b_dir = Path(str(args.b)).resolve() if str(args.b or "").strip() else None
    if a_dir is None and b_dir is None:
        a_dir, b_dir = _pick_latest_two(snap_root)

    if b_dir is None:
        sys.stdout.write("NO_SNAPSHOT\n")
        return 0

    if a_dir is None:
        sys.stdout.write(f"ONLY_ONE_SNAPSHOT b={_p(b_dir)}\n")
        return 0

    a_meta = _read_json(a_dir / "meta.json")
    b_meta = _read_json(b_dir / "meta.json")
    a_bundle = _read_json(a_dir / "oneclick_bundle.json")
    b_bundle = _read_json(b_dir / "oneclick_bundle.json")
    a_status = _read_json(a_dir / "oneclick_status.json")
    b_status = _read_json(b_dir / "oneclick_status.json")
    a_cr = _read_json(a_dir / "capital_readiness_report.json")
    b_cr = _read_json(b_dir / "capital_readiness_report.json")

    a_i = (a_bundle.get("internal_only_reduce_24h") if isinstance(a_bundle.get("internal_only_reduce_24h"), dict) else {}) or {}
    b_i = (b_bundle.get("internal_only_reduce_24h") if isinstance(b_bundle.get("internal_only_reduce_24h"), dict) else {}) or {}
    a_counts = a_i.get("counts", {}) if isinstance(a_i.get("counts", {}), dict) else {}
    b_counts = b_i.get("counts", {}) if isinstance(b_i.get("counts", {}), dict) else {}
    a_latest = a_i.get("latest_ts", {}) if isinstance(a_i.get("latest_ts", {}), dict) else {}
    b_latest = b_i.get("latest_ts", {}) if isinstance(b_i.get("latest_ts", {}), dict) else {}

    delta_total = int((b_i.get("total", 0) or 0)) - int((a_i.get("total", 0) or 0))
    delta_counts = _nonzero_deltas(a_counts, b_counts)
    latest_ts = _ts_delta(a_latest, b_latest)

    a_pause = bool(a_status.get("pause_entries", False))
    b_pause = bool(b_status.get("pause_entries", False))

    a_dec = str(a_cr.get("decision", "") or "").strip().upper()
    b_dec = str(b_cr.get("decision", "") or "").strip().upper()
    a_unlock = a_cr.get("unlock_in_min", None)
    b_unlock = b_cr.get("unlock_in_min", None)

    sys.stdout.write(f"SNAPDIFF a={_p(a_dir)} b={_p(b_dir)}\n")
    sys.stdout.write(f"EVIDENCE a_meta={_p(a_dir / 'meta.json')} b_meta={_p(b_dir / 'meta.json')}\n")
    sys.stdout.write(
        f"INTERNAL24H delta_total={delta_total} delta_counts={delta_counts} latest_ts={latest_ts}\n"
    )
    sys.stdout.write(f"PAUSE a={a_pause} b={b_pause}\n")
    sys.stdout.write(f"CAPITAL a={a_dec} b={b_dec} unlock_in_min_a={a_unlock} unlock_in_min_b={b_unlock}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

