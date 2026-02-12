import csv
import json
from pathlib import Path


def test_m23_passes_with_two_balanced_symbols(tmp_path: Path):
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    p = out / "execution_plan_latest.csv"
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["Symbol", "Weight"])
        w.writeheader()
        w.writerow({"Symbol": "BTCUSDT", "Weight": "0.5"})
        w.writerow({"Symbol": "ETHUSDT", "Weight": "0.5"})

    cfg = out / "cfg.json"
    cfg.write_text(json.dumps({"min_symbols": 2, "max_weight": 0.7, "max_hhi": 0.7}, ensure_ascii=False), encoding="utf-8")

    from tools.m23_plan_diversification_gate import main

    import sys

    old = sys.argv
    sys.argv = ["x", "--output-dir", str(out), "--cfg", str(cfg)]
    try:
        rc = main()
    finally:
        sys.argv = old
    assert rc == 0


def test_m23_fails_with_single_symbol_when_not_allowed(tmp_path: Path):
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    p = out / "execution_plan_latest.csv"
    with p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["Symbol", "Weight"])
        w.writeheader()
        w.writerow({"Symbol": "BTCUSDT", "Weight": "1.0"})

    cfg = out / "cfg.json"
    cfg.write_text(json.dumps({"min_symbols": 2, "max_weight": 0.7, "max_hhi": 0.7, "allow_single_symbol": False}, ensure_ascii=False), encoding="utf-8")

    from tools.m23_plan_diversification_gate import main

    import sys

    old = sys.argv
    sys.argv = ["x", "--output-dir", str(out), "--cfg", str(cfg)]
    try:
        rc = main()
    finally:
        sys.argv = old
    assert rc == 2

