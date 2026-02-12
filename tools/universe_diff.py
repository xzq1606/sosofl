import argparse
import csv
import json
from pathlib import Path


def _read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
        rd = csv.DictReader(f)
        headers = list(rd.fieldnames or [])
        rows = []
        for r in rd:
            rows.append({k: (v if v is not None else "") for k, v in r.items()})
        return headers, rows


def _find_symbol_col(headers: list[str]) -> str:
    for k in headers:
        if str(k).strip().lower() == "symbol":
            return k
    if headers:
        return headers[0]
    return "Symbol"


def _ensure_out_dir(out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def _write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_csv(path: Path, rows: list[dict[str, object]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=fieldnames)
        wr.writeheader()
        for r in rows:
            wr.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fieldnames})


def whitelist_diff(a_path: Path, b_path: Path, out_dir: Path) -> dict:
    a_headers, a_rows = _read_rows(a_path)
    b_headers, b_rows = _read_rows(b_path)
    a_sym_col = _find_symbol_col(a_headers)
    b_sym_col = _find_symbol_col(b_headers)

    a_syms = {str(r.get(a_sym_col, "") or "").strip() for r in a_rows}
    b_syms = {str(r.get(b_sym_col, "") or "").strip() for r in b_rows}
    a_syms.discard("")
    b_syms.discard("")

    added = sorted(b_syms - a_syms)
    removed = sorted(a_syms - b_syms)
    common = sorted(a_syms & b_syms)

    summary = {
        "a": a_path.as_posix(),
        "b": b_path.as_posix(),
        "counts": {"a": len(a_syms), "b": len(b_syms), "added": len(added), "removed": len(removed), "common": len(common)},
        "added": added,
        "removed": removed,
    }

    _write_json(out_dir / "whitelist_diff_summary.json", summary)
    _write_csv(out_dir / "whitelist_added.csv", [{"Symbol": s} for s in added], ["Symbol"])
    _write_csv(out_dir / "whitelist_removed.csv", [{"Symbol": s} for s in removed], ["Symbol"])
    return summary


def rank_diff(a_path: Path, b_path: Path, out_dir: Path) -> dict:
    a_headers, a_rows = _read_rows(a_path)
    b_headers, b_rows = _read_rows(b_path)
    a_sym_col = _find_symbol_col(a_headers)
    b_sym_col = _find_symbol_col(b_headers)

    a_rank: dict[str, int] = {}
    a_row: dict[str, dict[str, str]] = {}
    for i, r in enumerate(a_rows, start=1):
        s = str(r.get(a_sym_col, "") or "").strip()
        if not s:
            continue
        if s not in a_rank:
            a_rank[s] = i
            a_row[s] = r

    b_rank: dict[str, int] = {}
    b_row: dict[str, dict[str, str]] = {}
    for i, r in enumerate(b_rows, start=1):
        s = str(r.get(b_sym_col, "") or "").strip()
        if not s:
            continue
        if s not in b_rank:
            b_rank[s] = i
            b_row[s] = r

    union = sorted(set(a_rank.keys()) | set(b_rank.keys()))

    prefer_cols = [
        "Net PnL (Total)",
        "CostAdjNetPnL",
        "ReturnPct",
        "CostAdjReturnPct",
        "Trade Count",
        "Max Drawdown",
        "PnL_to_DD",
        "QuoteVolume24h",
    ]

    def pick_cols(headers: list[str]) -> list[str]:
        out = []
        for c in prefer_cols:
            if c in headers:
                out.append(c)
        return out

    a_cols = pick_cols(a_headers)
    b_cols = pick_cols(b_headers)

    out_rows: list[dict[str, object]] = []
    for s in union:
        ra = a_rank.get(s)
        rb = b_rank.get(s)
        status = "common" if (ra is not None and rb is not None) else ("added" if rb is not None else "removed")
        row = {"Symbol": s, "status": status, "rank_a": ra, "rank_b": rb, "delta_rank_b_minus_a": (rb - ra) if (ra and rb) else None}
        ar = a_row.get(s) or {}
        br = b_row.get(s) or {}
        for c in sorted(set(a_cols) | set(b_cols)):
            row[f"a.{c}"] = ar.get(c, "")
            row[f"b.{c}"] = br.get(c, "")
        out_rows.append(row)

    fieldnames = ["Symbol", "status", "rank_a", "rank_b", "delta_rank_b_minus_a"]
    metric_cols = []
    for c in sorted(set(a_cols) | set(b_cols)):
        metric_cols.extend([f"a.{c}", f"b.{c}"])
    fieldnames += metric_cols
    _write_csv(out_dir / "rank_diff.csv", out_rows, fieldnames)

    summary = {
        "a": a_path.as_posix(),
        "b": b_path.as_posix(),
        "counts": {
            "a": len(a_rank),
            "b": len(b_rank),
            "added": len([1 for s in union if s not in a_rank and s in b_rank]),
            "removed": len([1 for s in union if s in a_rank and s not in b_rank]),
            "common": len([1 for s in union if s in a_rank and s in b_rank]),
        },
        "out_rank_diff_csv": (out_dir / "rank_diff.csv").as_posix(),
    }
    _write_json(out_dir / "rank_diff_summary.json", summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_wl = sub.add_parser("whitelist")
    p_wl.add_argument("--a", required=True)
    p_wl.add_argument("--b", required=True)
    p_wl.add_argument("--out-dir", default="")

    p_rank = sub.add_parser("rank")
    p_rank.add_argument("--a", required=True)
    p_rank.add_argument("--b", required=True)
    p_rank.add_argument("--out-dir", default="")

    args = ap.parse_args(argv)
    if str(args.out_dir).strip():
        out_dir = Path(args.out_dir).resolve()
    else:
        try:
            from tools.runtime_env import get_output_dir

            base = Path(get_output_dir()).resolve()
        except Exception:
            import os

            base = Path(str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "output").resolve()
        out_dir = base / "universe_diff"
    out_dir = _ensure_out_dir(out_dir)

    if args.cmd == "whitelist":
        whitelist_diff(Path(args.a).resolve(), Path(args.b).resolve(), out_dir)
        return 0
    if args.cmd == "rank":
        rank_diff(Path(args.a).resolve(), Path(args.b).resolve(), out_dir)
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
