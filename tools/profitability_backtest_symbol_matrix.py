import argparse
import csv
import json
import time
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _load_json(path: Path) -> dict:
    obj = json.loads(path.read_text(encoding="utf-8", errors="ignore") or "{}")
    return obj if isinstance(obj, dict) else {}


def _latest_report_json(report_dir: Path) -> Path | None:
    if not report_dir.exists():
        return None
    xs = sorted(report_dir.glob("profitability_feasibility_report_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return xs[0] if xs else None


def _pick_symbol(summary: dict) -> str:
    return str(summary.get("symbol") or summary.get("Symbol") or "").strip()


def _pick_return_pct(summary: dict) -> float:
    for k in ["Net ReturnPct", "Net Return Pct", "net_return_pct"]:
        if k in summary:
            try:
                return float(summary.get(k, 0.0) or 0.0)
            except Exception:
                return 0.0
    return 0.0


def _bundle_symbol_returns(bundle_path: Path) -> dict[str, float]:
    if not bundle_path.exists():
        return {}
    bundle = _load_json(bundle_path)
    out: dict[str, float] = {}
    summaries = bundle.get("summaries", [])
    if not isinstance(summaries, list):
        return {}
    for s in summaries:
        if not isinstance(s, dict):
            continue
        sym = _pick_symbol(s)
        if not sym:
            continue
        out[sym] = _pick_return_pct(s)
    return out


def _scenario_kind(name: str) -> str:
    if name.startswith("base_"):
        return "baseline"
    if name.startswith("stress_"):
        return "stress"
    return "other"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report-json", default="")
    ap.add_argument("--output-dir", default="reports")
    ap.add_argument("--write-prefix", default="")
    ap.add_argument("--only-prefixes", default="base_90d_,stress_90d_")
    args = ap.parse_args(argv)

    out_root = Path(str(args.output_dir or "reports")).resolve()
    report_dir = out_root / "backtests"
    report_json = str(args.report_json or "").strip()
    if report_json:
        rep_path = Path(report_json).resolve()
    else:
        rep_path = _latest_report_json(report_dir)
        if rep_path is None:
            raise SystemExit(f"no report json found under: {report_dir.as_posix()}")

    rep = _load_json(rep_path)
    results = rep.get("results", [])
    if not isinstance(results, list):
        raise SystemExit("invalid report: results not list")

    prefixes = [p.strip() for p in str(args.only_prefixes or "").split(",") if p.strip()]
    parents: dict[str, dict] = {}
    segs_by_parent: dict[str, list[dict]] = {}
    symbols_set: set[str] = set()

    for r in results:
        if not isinstance(r, dict):
            continue
        sc = r.get("scenario", {}) if isinstance(r.get("scenario", {}), dict) else {}
        name = str(sc.get("name") or "").strip()
        if not name or (prefixes and not any(name.startswith(p) for p in prefixes)):
            continue
        parent = str(sc.get("segment_parent") or "").strip()
        bundle_path_raw = r.get("bundle_path")
        bundle_path = Path(str(bundle_path_raw)).resolve() if bundle_path_raw else None
        sym_returns = _bundle_symbol_returns(bundle_path) if bundle_path is not None else {}
        symbols_set.update(sym_returns.keys())
        entry = {
            "name": name,
            "kind": _scenario_kind(name),
            "days": int(sc.get("days", 0) or 0),
            "end_offset_days": int(sc.get("end_offset_days", 0) or 0),
            "segment_window": str(sc.get("segment_window") or ""),
            "bundle_path": str(bundle_path).replace("\\", "/") if bundle_path is not None else "",
            "symbol_returns": sym_returns,
        }
        if not parent:
            parents[name] = entry
        else:
            segs_by_parent.setdefault(parent, []).append(entry)

    symbols = sorted(symbols_set)
    if not symbols:
        raise SystemExit("no symbols found from bundles")

    tag = int(_utc_ms())
    prefix = str(args.write_prefix or "").strip()
    if not prefix:
        prefix = str(report_dir / f"profitability_symbol_matrix_{tag}")
    out_csv = Path(prefix).with_suffix(".csv").resolve()
    out_json = Path(prefix).with_suffix(".json").resolve()

    rows: list[dict] = []
    summary: dict = {
        "report_json": str(rep_path).replace("\\", "/"),
        "generated_at_utc_ms": tag,
        "prefixes": prefixes,
        "parents": [],
        "outputs": {"csv": out_csv.as_posix(), "json": out_json.as_posix()},
    }

    for parent_name in sorted(parents.keys()):
        segs = segs_by_parent.get(parent_name, [])
        segs_sorted = sorted(segs, key=lambda e: int(e.get("end_offset_days", 0) or 0), reverse=True)
        windows = [(e.get("segment_window") or f"endoff{e.get('end_offset_days',0)}") for e in segs_sorted]
        if not windows:
            continue
        win_pos_ratio: list[dict] = []
        for e in segs_sorted:
            rets = e.get("symbol_returns", {}) if isinstance(e.get("symbol_returns", {}), dict) else {}
            pos = 0
            tot = 0
            for sym in symbols:
                if sym not in rets:
                    continue
                tot += 1
                if float(rets.get(sym, 0.0) or 0.0) > 0.0:
                    pos += 1
            win_pos_ratio.append({"segment_window": e.get("segment_window", ""), "pos_ratio": (pos / tot) if tot else 0.0, "n": tot})

        worst_by_symbol: list[tuple[float, str]] = []
        always_neg: list[str] = []
        for sym in symbols:
            xs = []
            for e in segs_sorted:
                rets = e.get("symbol_returns", {}) if isinstance(e.get("symbol_returns", {}), dict) else {}
                if sym in rets:
                    xs.append(float(rets.get(sym, 0.0) or 0.0))
            if xs:
                worst = min(xs)
                worst_by_symbol.append((worst, sym))
                if all(v < 0.0 for v in xs):
                    always_neg.append(sym)

        worst_by_symbol.sort(key=lambda x: x[0])
        summary["parents"].append(
            {
                "scenario": parent_name,
                "kind": parents[parent_name].get("kind", ""),
                "windows": windows,
                "window_pos_ratio": win_pos_ratio,
                "always_negative_symbols": always_neg,
                "worst_symbols": [{"symbol": s, "worst_return_pct": v} for v, s in worst_by_symbol[:10]],
            }
        )

        for sym in symbols:
            row = {"scenario": parent_name, "kind": parents[parent_name].get("kind", ""), "symbol": sym}
            for e in segs_sorted:
                key = str(e.get("segment_window") or f"endoff{e.get('end_offset_days',0)}")
                rets = e.get("symbol_returns", {}) if isinstance(e.get("symbol_returns", {}), dict) else {}
                row[key] = float(rets.get(sym, 0.0) or 0.0) * 100.0 if sym in rets else ""
            rows.append(row)

    fields: list[str] = ["scenario", "kind", "symbol"]
    all_cols: set[str] = set()
    for r in rows:
        for k in r.keys():
            if k not in {"scenario", "kind", "symbol"}:
                all_cols.add(k)
    fields.extend(sorted(all_cols))

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fields)
        wr.writeheader()
        for r in rows:
            wr.writerow(r)

    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "report_json": summary["report_json"], "out_csv": out_csv.as_posix(), "out_json": out_json.as_posix()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

