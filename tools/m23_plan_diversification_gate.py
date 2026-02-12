from __future__ import annotations

import argparse
import json
import time
from pathlib import Path


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(_read_text(path))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _read_csv_weights(path: Path) -> dict[str, float]:
    if not path.exists():
        return {}
    try:
        import csv

        rows = list(csv.DictReader(_read_text(path).splitlines()))
    except Exception:
        return {}
    w: dict[str, float] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        sym = str(r.get("Symbol", "") or "").strip()
        if not sym:
            continue
        try:
            wt = float(r.get("Weight", 0.0) or 0.0)
        except Exception:
            wt = 0.0
        w[sym] = float(wt)
    return w


def _hhi(weights: dict[str, float]) -> float:
    xs = [float(v) for v in weights.values() if v is not None]
    return float(sum(x * x for x in xs))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="reports")
    ap.add_argument("--cfg", default="")
    args = ap.parse_args()

    out_dir = Path(str(args.output_dir or "").strip() or "reports")
    cfg_path = Path(str(args.cfg or "").strip()) if str(args.cfg or "").strip() else None
    cfg = _read_json(cfg_path) if cfg_path and cfg_path.exists() else {}

    min_symbols = int(cfg.get("min_symbols", 2) or 2)
    max_weight = float(cfg.get("max_weight", 0.7) or 0.7)
    max_hhi = float(cfg.get("max_hhi", 0.7) or 0.7)
    allow_single_symbol = bool(cfg.get("allow_single_symbol", False))

    plan_path = out_dir / "execution_plan_latest.csv"
    weights = _read_csv_weights(plan_path)
    syms = sorted(list(weights.keys()))
    n = int(len(syms))
    mx = float(max(weights.values()) if weights else 0.0)
    hhi = float(_hhi(weights))
    top5 = sorted([{"symbol": s, "weight": float(weights[s])} for s in syms], key=lambda x: float(x["weight"]), reverse=True)[:5]

    ok = True
    reasons: list[str] = []
    if not plan_path.exists():
        ok = False
        reasons.append("missing_execution_plan_latest")
    if not allow_single_symbol and n < int(min_symbols):
        ok = False
        reasons.append(f"symbols={n} need>={int(min_symbols)}")
    if mx > float(max_weight) + 1e-12:
        ok = False
        reasons.append(f"max_weight={mx:.6f} cap={float(max_weight):.6f}")
    if hhi > float(max_hhi) + 1e-12:
        ok = False
        reasons.append(f"hhi={hhi:.6f} cap={float(max_hhi):.6f}")

    report = {
        "ok": bool(ok),
        "ts_ms": int(time.time() * 1000),
        "output_dir": out_dir.as_posix(),
        "inputs": {
            "cfg": cfg_path.as_posix() if cfg_path else None,
            "min_symbols": int(min_symbols),
            "max_weight": float(max_weight),
            "max_hhi": float(max_hhi),
            "allow_single_symbol": bool(allow_single_symbol),
        },
        "plan": {
            "path": plan_path.as_posix(),
            "symbols": int(n),
            "max_weight": float(mx),
            "hhi": float(hhi),
            "top5": top5,
        },
        "reasons": reasons,
    }
    rep_path = out_dir / "m23_plan_diversification_report.json"
    rep_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": bool(ok), "reasons": reasons, "report": rep_path.as_posix()}, ensure_ascii=False))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())

