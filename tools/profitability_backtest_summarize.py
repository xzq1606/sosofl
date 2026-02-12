from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _load_json(path: Path) -> dict | None:
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _percentile(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    xs = sorted(vals)
    if len(xs) == 1:
        return float(xs[0])
    p = min(100.0, max(0.0, float(p)))
    k = (len(xs) - 1) * (p / 100.0)
    f = int(k)
    c = min(len(xs) - 1, f + 1)
    if f == c:
        return float(xs[f])
    d0 = xs[f] * (c - k)
    d1 = xs[c] * (k - f)
    return float(d0 + d1)


def _summarize_bundle(bundle: dict) -> dict:
    summaries = bundle.get("summaries", []) if isinstance(bundle, dict) else []
    returns: list[float] = []
    for s in summaries:
        if not isinstance(s, dict):
            continue
        for k in ["Net ReturnPct", "Net Return Pct", "net_return_pct"]:
            if k in s:
                try:
                    returns.append(float(s.get(k, 0.0) or 0.0))
                except Exception:
                    pass
                break
    return {
        "symbols": int(bundle.get("aggregate", {}).get("symbols", 0) or 0),
        "p10_return_pct": _percentile(returns, 10.0),
        "p50_return_pct": _percentile(returns, 50.0),
        "p90_return_pct": _percentile(returns, 90.0),
        "mean_return_pct": (sum(returns) / len(returns)) if returns else 0.0,
        "min_return_pct": min(returns) if returns else 0.0,
        "max_return_pct": max(returns) if returns else 0.0,
    }


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    args = ap.parse_args()

    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    out_root = Path(output_dir).resolve()
    backtests = out_root / "backtests"

    bundles = sorted(backtests.glob("trend_directional_perp_*d_dynamic/bundle_*.json"), key=lambda p: p.stat().st_mtime)
    rows: list[dict] = []
    for p in bundles:
        b = _load_json(p)
        if not b:
            continue
        summ = _summarize_bundle(b)
        rows.append({"bundle": str(p).replace("\\", "/"), "summary": summ, "ts_ms": int(b.get("ts_ms", 0) or 0)})

    lines: list[str] = []
    lines.append("# 盈利性回测汇总（trend_directional_perp）")
    lines.append("")
    lines.append(f"- output_dir: {out_root.as_posix()}")
    lines.append(f"- bundles: {len(rows)}")
    lines.append("")
    lines.append("| bundle | symbols | p50回报(%) | p10回报(%) | p90回报(%) | mean回报(%) |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for r in rows[-50:]:
        s = r["summary"]
        lines.append(
            f"| {r['bundle']} | {s.get('symbols',0)} | {float(s.get('p50_return_pct',0) or 0)*100.0:.2f} | {float(s.get('p10_return_pct',0) or 0)*100.0:.2f} | {float(s.get('p90_return_pct',0) or 0)*100.0:.2f} | {float(s.get('mean_return_pct',0) or 0)*100.0:.2f} |"
        )
    lines.append("")

    out_md = backtests / f"profitability_backtest_summary_{_utc_ms()}.md"
    _write_text(out_md, "\n".join(lines).rstrip() + "\n")
    print(json.dumps({"summary_md": str(out_md).replace("\\", "/")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
