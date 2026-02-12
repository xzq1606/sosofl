from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path
from typing import Any


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _parse_float(x: Any) -> float:
    try:
        return float(x)
    except Exception:
        return 0.0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--matrix-csv", required=True)
    ap.add_argument("--output-dir", default="reports")
    ap.add_argument("--windows", default="[30d_ago,0d_ago]")
    ap.add_argument("--kinds", default="baseline,stress")
    ap.add_argument("--min-symbols", type=int, default=5)
    ap.add_argument("--deny-symbols", default="")
    ap.add_argument("--out-csv", default="")
    args = ap.parse_args(argv)

    matrix_csv = Path(str(args.matrix_csv)).resolve()
    out_dir = Path(str(args.output_dir or "reports")).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    windows_raw = str(args.windows or "").strip()
    if windows_raw.startswith("[") and windows_raw.endswith("]"):
        want_windows = [windows_raw]
    else:
        want_windows = [w.strip() for w in windows_raw.split(";") if w.strip()]
    want_kinds = [k.strip() for k in str(args.kinds or "").split(",") if k.strip()]
    if not want_windows:
        want_windows = ["[30d_ago,0d_ago]"]
    if not want_kinds:
        want_kinds = ["baseline", "stress"]

    deny = {s.strip() for s in str(args.deny_symbols or "").split(",") if s.strip()}

    scenario_rows: dict[tuple[str, str], dict[str, dict[str, float]]] = {}
    windows_in_csv: list[str] = []
    with matrix_csv.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        rd = csv.DictReader(f)
        headers = [str(h or "").strip() for h in (rd.fieldnames or [])]
        for h in headers[3:]:
            if h:
                windows_in_csv.append(h)
        for r in rd:
            scenario = str((r or {}).get("scenario", "") or "").strip()
            kind = str((r or {}).get("kind", "") or "").strip()
            symbol = str((r or {}).get("symbol", "") or "").strip()
            if not scenario or not kind or not symbol:
                continue
            key = (scenario, kind)
            by_sym = scenario_rows.setdefault(key, {})
            by_win = by_sym.setdefault(symbol, {})
            for w in windows_in_csv:
                by_win[w] = _parse_float((r or {}).get(w))

    kinds_present = sorted({k for _, k in scenario_rows.keys()})
    chosen: list[tuple[str, str]] = []
    for kind in want_kinds:
        found = None
        for (sc, k) in scenario_rows.keys():
            if k == kind:
                found = (sc, k)
                break
        if found is not None:
            chosen.append(found)

    if not chosen:
        raise SystemExit(f"no scenarios found for kinds={want_kinds}, kinds_present={kinds_present}")

    symbols_sets: list[set[str]] = []
    for key in chosen:
        symbols_sets.append(set(scenario_rows.get(key, {}).keys()))
    common = set.intersection(*symbols_sets) if symbols_sets else set()

    picked: list[str] = []
    for sym in sorted(common):
        if sym in deny:
            continue
        ok = True
        for key in chosen:
            by_win = scenario_rows.get(key, {}).get(sym, {})
            for w in want_windows:
                if float(by_win.get(w, 0.0)) <= 0.0:
                    ok = False
                    break
            if not ok:
                break
        if ok:
            picked.append(sym)

    ts = _utc_ms()
    out_csv_arg = str(args.out_csv or "").strip()
    if out_csv_arg:
        out_csv = Path(out_csv_arg)
        if not out_csv.is_absolute():
            out_csv = Path(__file__).resolve().parents[1] / out_csv
        out_csv = out_csv.resolve()
    else:
        out_csv = out_dir / "whitelists" / f"symbols_whitelist_robust_{ts}.csv"
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=["Symbol"])
        wr.writeheader()
        for s in picked:
            wr.writerow({"Symbol": s})

    out_json = out_csv.with_suffix(".json")
    out = {
        "matrix_csv": str(matrix_csv).replace("\\", "/"),
        "windows_in_csv": windows_in_csv,
        "selected_windows": want_windows,
        "selected_kinds": want_kinds,
        "deny_symbols": sorted(list(deny)),
        "selected_scenarios": [{"scenario": sc, "kind": k} for sc, k in chosen],
        "n_common": len(common),
        "n_selected": len(picked),
        "symbols": picked,
        "out_csv": str(out_csv).replace("\\", "/"),
    }
    out_json.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False))

    if len(picked) < int(args.min_symbols):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
