from __future__ import annotations

import argparse
import csv
import json
import os
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _to_int(x, default: int = 0) -> int:
    try:
        return int(float(x))
    except Exception:
        return int(default)


def build_reports(output_dir: str, cfg_path: str = "configs/strategy_module_template_policy.json") -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    mod = str(cfg.get("module", "example") or "example").strip() or "example"

    cand_cfg = cfg.get("candidates", {}) if isinstance(cfg.get("candidates", {}), dict) else {}
    gate_cfg = cfg.get("gate", {}) if isinstance(cfg.get("gate", {}), dict) else {}

    cand_json_name = str(cand_cfg.get("json", f"{mod}_candidates.json") or f"{mod}_candidates.json")
    cand_csv_name = str(cand_cfg.get("csv", f"{mod}_candidates.csv") or f"{mod}_candidates.csv")
    topn = max(0, _to_int(cand_cfg.get("topn", 10), 10))

    gate_json_name = str(gate_cfg.get("json", f"{mod}_gate_report.json") or f"{mod}_gate_report.json")
    min_eligible = max(0, _to_int(gate_cfg.get("min_eligible", 1), 1))
    ok_mult = float(gate_cfg.get("ok_weight_mult", 1.0) or 1.0)
    no_go_mult = float(gate_cfg.get("no_go_weight_mult", 0.0) or 0.0)

    now_ms = _now_ms()

    demo = [
        {"symbol": "BTC/USDT", "score": 1.0, "eligible": True, "no_go_reason": "", "meta": {"kind": "template"}},
        {"symbol": "ETH/USDT", "score": 0.5, "eligible": False, "no_go_reason": "template_blocked", "meta": {"kind": "template"}},
    ]
    demo.sort(key=lambda x: float(x.get("score", 0.0) or 0.0), reverse=True)
    demo = demo[:topn] if topn > 0 else demo

    cand_payload = {
        "ts_ms": now_ms,
        "schema": f"{mod}_candidates_v1",
        "output_dir": out_root.as_posix(),
        "inputs": {"cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/")},
        "results": demo,
    }

    cand_json_path = out_root / cand_json_name
    cand_csv_path = out_root / cand_csv_name
    cand_json_path.parent.mkdir(parents=True, exist_ok=True)
    cand_json_path.write_text(json.dumps(cand_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with cand_csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["symbol", "score", "eligible", "no_go_reason"])
        w.writeheader()
        for r in demo:
            w.writerow(
                {
                    "symbol": str(r.get("symbol", "") or ""),
                    "score": float(r.get("score", 0.0) or 0.0),
                    "eligible": 1 if bool(r.get("eligible", False)) else 0,
                    "no_go_reason": str(r.get("no_go_reason", "") or ""),
                }
            )

    eligible_n = sum(1 for r in demo if isinstance(r, dict) and bool(r.get("eligible", False)))
    ok = eligible_n >= min_eligible
    reasons = [] if ok else [f"insufficient_eligible n={eligible_n} need={min_eligible}"]
    gate_payload = {
        "ts_ms": now_ms,
        "schema": f"{mod}_gate_v1",
        "ok": bool(ok),
        "reasons": reasons,
        "decision_weight_mult": float(ok_mult if ok else no_go_mult),
        "refs": {"candidates": cand_json_path.as_posix()},
        "inputs": {
            "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
            "min_eligible": int(min_eligible),
            "ok_weight_mult": float(ok_mult),
            "no_go_weight_mult": float(no_go_mult),
        },
    }
    gate_path = out_root / gate_json_name
    gate_path.write_text(json.dumps(gate_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "output_dir": out_root.as_posix(),
        "candidates_json": cand_json_path.as_posix(),
        "candidates_csv": cand_csv_path.as_posix(),
        "gate_report": gate_path.as_posix(),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/strategy_module_template_policy.json")
    args = ap.parse_args()
    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_reports(out, str(args.cfg))
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

