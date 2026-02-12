import argparse
import json
from pathlib import Path

import pandas as pd


def _read_plan(path: str) -> pd.DataFrame:
    p = Path(path)
    df = pd.read_csv(p)
    ren = {}
    for src, dst in {"symbol": "Symbol", "ticker": "Symbol", "weight": "Weight", "strategy": "Strategy"}.items():
        if src in df.columns and dst not in df.columns:
            ren[src] = dst
    if ren:
        df = df.rename(columns=ren)
    for c in ["Symbol", "Strategy", "Weight"]:
        if c not in df.columns:
            df[c] = ""
    df["Symbol"] = df["Symbol"].astype(str)
    df["Strategy"] = df["Strategy"].astype(str)
    df["Weight"] = pd.to_numeric(df["Weight"], errors="coerce").fillna(0.0).astype(float)
    return df[["Symbol", "Strategy", "Weight"]]


def _summarize(df: pd.DataFrame) -> dict:
    if df is None or df.empty:
        return {"rows": 0, "symbols": 0, "weight_sum": 0.0}
    return {"rows": int(df.shape[0]), "symbols": int(df["Symbol"].nunique()), "weight_sum": float(df["Weight"].sum())}


def _to_md(obj: dict) -> str:
    cur = obj["current"]
    stg = obj["staging"]
    lines = []
    lines.append("# Plan Diff")
    lines.append("")
    lines.append(f"- current: {cur['plan_path']} (symbols={cur['symbols']} weight_sum={cur['weight_sum']:.6f})")
    lines.append(f"- staging: {stg['plan_path']} (symbols={stg['symbols']} weight_sum={stg['weight_sum']:.6f})")
    lines.append("")

    def tbl(title: str, rows: list[dict], cols: list[str]):
        lines.append(f"## {title}")
        if not rows:
            lines.append("(none)")
            lines.append("")
            return
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("|" + "|".join(["---"] * len(cols)) + "|")
        for r in rows:
            lines.append("| " + " | ".join([str(r.get(c, "")) for c in cols]) + " |")
        lines.append("")

    tbl("Added", obj.get("symbols_added", []), ["Symbol", "weight_stg"])
    tbl("Removed", obj.get("symbols_removed", []), ["Symbol", "weight_cur"])
    tbl("Changed", obj.get("symbols_changed", []), ["Symbol", "weight_cur", "weight_stg", "delta"])
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--current", required=True)
    ap.add_argument("--staging", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--name", default="plan_diff")
    args = ap.parse_args()

    cur = _read_plan(args.current)
    stg = _read_plan(args.staging)

    sym_cur = cur.groupby("Symbol", as_index=False)["Weight"].sum().rename(columns={"Weight": "weight_cur"})
    sym_stg = stg.groupby("Symbol", as_index=False)["Weight"].sum().rename(columns={"Weight": "weight_stg"})
    sym = sym_cur.merge(sym_stg, on="Symbol", how="outer").fillna(0.0)
    sym["delta"] = sym["weight_stg"] - sym["weight_cur"]
    sym["abs_delta"] = sym["delta"].abs()

    add = sym[sym["weight_cur"].eq(0) & sym["weight_stg"].gt(0)].sort_values("weight_stg", ascending=False)
    rm = sym[sym["weight_cur"].gt(0) & sym["weight_stg"].eq(0)].sort_values("weight_cur", ascending=False)
    ch = sym[sym["weight_cur"].gt(0) & sym["weight_stg"].gt(0) & sym["abs_delta"].gt(1e-12)].sort_values("abs_delta", ascending=False)

    obj = {
        "current": {"plan_path": str(Path(args.current).as_posix()), **_summarize(cur)},
        "staging": {"plan_path": str(Path(args.staging).as_posix()), **_summarize(stg)},
        "symbols_added": add[["Symbol", "weight_stg"]].head(200).to_dict(orient="records"),
        "symbols_removed": rm[["Symbol", "weight_cur"]].head(200).to_dict(orient="records"),
        "symbols_changed": ch[["Symbol", "weight_cur", "weight_stg", "delta"]].head(200).to_dict(orient="records"),
    }

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_json = out_dir / f"{args.name}.json"
    out_md = out_dir / f"{args.name}.md"
    out_json.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out_md.write_text(_to_md(obj), encoding="utf-8")
    print(out_json.as_posix())
    print(out_md.as_posix())


if __name__ == "__main__":
    main()

