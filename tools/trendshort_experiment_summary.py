import argparse
import csv
import json
from pathlib import Path


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8", errors="ignore") or "{}")


def _find_bundle(dir_path: Path) -> Path | None:
    if dir_path.is_file() and dir_path.name.startswith("bundle_") and dir_path.suffix == ".json":
        return dir_path
    if dir_path.is_dir():
        bundles = sorted(dir_path.rglob("bundle_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        return bundles[0] if bundles else None
    return None


def _write_csv(path: Path, rows: list[dict], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fieldnames)
        wr.writeheader()
        for r in rows:
            wr.writerow({k: r.get(k, "") for k in fieldnames})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", nargs="+", required=True, help="variant_name=path_to_bundle_or_dir")
    ap.add_argument("--out-dir", default="temp_debug/trendshort_experiments")
    ap.add_argument("--baseline-variant", default="", help="variant name used to compute delta_mean_return_pct")
    args = ap.parse_args(argv)

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    rows: list[dict] = []
    for spec in args.variants:
        if "=" not in str(spec):
            raise SystemExit(f"invalid variant spec (need name=path): {spec}")
        name, raw = str(spec).split("=", 1)
        name = name.strip()
        p = Path(raw.strip()).resolve()
        b = _find_bundle(p)
        if b is None:
            raise SystemExit(f"bundle not found under: {p.as_posix()}")
        obj = _read_json(b)
        agg = obj.get("aggregate", {}) if isinstance(obj.get("aggregate", {}), dict) else {}
        rows.append(
            {
                "variant": name,
                "bundle": b.as_posix(),
                "symbols": agg.get("symbols", ""),
                "mean_return_pct": agg.get("mean_return_pct", ""),
                "p10_return_pct": agg.get("p10_return_pct", ""),
                "p50_return_pct": agg.get("p50_return_pct", ""),
                "p90_return_pct": agg.get("p90_return_pct", ""),
                "min_return_pct": agg.get("min_return_pct", ""),
                "max_return_pct": agg.get("max_return_pct", ""),
            }
        )

    baseline_name = str(args.baseline_variant or "").strip()
    baseline_mean = None
    if baseline_name:
        for r in rows:
            if str(r.get("variant", "") or "") == baseline_name:
                try:
                    baseline_mean = float(r.get("mean_return_pct") or 0.0)
                except Exception:
                    baseline_mean = 0.0
                break
    if baseline_mean is not None:
        for r in rows:
            try:
                cur = float(r.get("mean_return_pct") or 0.0)
            except Exception:
                cur = 0.0
            r["delta_mean_return_pct"] = float(cur) - float(baseline_mean)

    rows_sorted = sorted(rows, key=lambda r: float(r.get("mean_return_pct") or 0.0), reverse=True)
    fieldnames = [
        "variant",
        "symbols",
        "mean_return_pct",
        "delta_mean_return_pct",
        "p10_return_pct",
        "p50_return_pct",
        "p90_return_pct",
        "min_return_pct",
        "max_return_pct",
        "bundle",
    ]
    _write_csv(out_dir / "trendshort_experiment_summary.csv", rows_sorted, fieldnames)
    (out_dir / "trendshort_experiment_summary.json").write_text(
        json.dumps({"rows": rows_sorted}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({"out_dir": out_dir.as_posix(), "rows": rows_sorted}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
