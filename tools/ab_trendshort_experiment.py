from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base or {})
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out.get(k) or {}, v)
        else:
            out[k] = v
    return out


def _extract_symbol_returns(report: dict) -> dict[str, float]:
    out: dict[str, float] = {}
    for s in report.get("summaries", []) if isinstance(report.get("summaries", []), list) else []:
        if not isinstance(s, dict) or not bool(s.get("ok", False)):
            continue
        sym = str(s.get("symbol", "") or "").strip()
        m = s.get("metrics", {}) if isinstance(s.get("metrics", {}), dict) else {}
        try:
            v = float(m.get("Net ReturnPct", 0.0) or 0.0)
        except Exception:
            v = 0.0
        if sym:
            out[sym] = float(v)
    return out


def compare_reports(a: dict, b: dict, name_a: str = "A", name_b: str = "B") -> dict:
    agg_a = a.get("aggregate", {}) if isinstance(a.get("aggregate", {}), dict) else {}
    agg_b = b.get("aggregate", {}) if isinstance(b.get("aggregate", {}), dict) else {}
    keys = ["mean_return_pct", "p10_return_pct", "p50_return_pct", "p90_return_pct", "min_return_pct", "max_return_pct", "symbols_ok"]
    delta = {}
    for k in keys:
        try:
            va = float(agg_a.get(k, 0.0) or 0.0)
            vb = float(agg_b.get(k, 0.0) or 0.0)
            delta[k] = float(vb - va)
        except Exception:
            delta[k] = None
    sym_a = _extract_symbol_returns(a)
    sym_b = _extract_symbol_returns(b)
    all_syms = sorted(set(sym_a.keys()) | set(sym_b.keys()))
    per_symbol = []
    for sym in all_syms:
        va = float(sym_a.get(sym, 0.0))
        vb = float(sym_b.get(sym, 0.0))
        per_symbol.append({"symbol": sym, f"{name_a}_return_pct": va, f"{name_b}_return_pct": vb, "delta": float(vb - va)})
    per_symbol.sort(key=lambda x: float(x.get("delta", 0.0)), reverse=True)
    return {
        "ts_ms": int(time.time() * 1000),
        "kind": "AB_COMPARE_TREND_SHORT",
        "A": {"run_id": a.get("run_id"), "aggregate": agg_a, "cfg": a.get("cfg")},
        "B": {"run_id": b.get("run_id"), "aggregate": agg_b, "cfg": b.get("cfg")},
        "delta_B_minus_A": delta,
        "per_symbol": per_symbol,
    }


def _to_markdown(rep: dict) -> str:
    lines = []
    lines.append("# TrendShort A/B 对照报告")
    lines.append("")
    d = rep.get("delta_B_minus_A", {}) if isinstance(rep.get("delta_B_minus_A", {}), dict) else {}
    lines.append("## 摘要（B - A）")
    for k in ["symbols_ok", "mean_return_pct", "p50_return_pct", "p10_return_pct", "p90_return_pct", "min_return_pct", "max_return_pct"]:
        lines.append(f"- {k}: {d.get(k)}")
    lines.append("")
    lines.append("## 分标的（按 delta 排序）")
    lines.append("| symbol | A_return_pct | B_return_pct | delta |")
    lines.append("|---|---:|---:|---:|")
    for row in rep.get("per_symbol", []) if isinstance(rep.get("per_symbol", []), list) else []:
        lines.append(f"| {row.get('symbol')} | {row.get('A_return_pct')} | {row.get('B_return_pct')} | {row.get('delta')} |")
    lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--ab-cfg", default="configs/ab_trendshort_example.json")
    ap.add_argument("--run-id", default="")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    out_root = Path(output_dir).resolve()
    ab_cfg = _read_json(Path(str(args.ab_cfg)).resolve())
    base_path = Path(str(ab_cfg.get("base_cfg", "configs/research_trendshort_minimal.json"))).resolve()
    base_cfg = _read_json(base_path)
    variants = ab_cfg.get("variants", {}) if isinstance(ab_cfg.get("variants", {}), dict) else {}

    rid = str(args.run_id or "").strip() or time.strftime("%Y%m%d_%H%M%S", time.gmtime())

    from tools.research_trendshort_minimal import run_one

    rep_by = {}
    for name in sorted(variants.keys()):
        cfg = _deep_merge(base_cfg, variants.get(name, {}) if isinstance(variants.get(name, {}), dict) else {})
        rep_by[name] = run_one(out_root, cfg, f"{rid}_{name}")

    if "A" not in rep_by or "B" not in rep_by:
        raise SystemExit("ab-cfg must contain variants A and B")

    cmp_rep = compare_reports(rep_by["A"], rep_by["B"], "A", "B")
    out_dir = out_root / "research_runs" / rid / "ab"
    _write_json(out_dir / "ab_compare_report.json", cmp_rep)
    (out_dir / "ab_compare_report.md").write_text(_to_markdown(cmp_rep), encoding="utf-8")
    print(json.dumps({"ok": True, "dir": out_dir.as_posix()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

