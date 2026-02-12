import argparse
import json
from pathlib import Path


def _load_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore") or "{}")
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _latest_matrix_json(report_dir: Path) -> Path | None:
    if not report_dir.exists():
        return None
    xs = sorted(report_dir.glob("profitability_symbol_matrix_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return xs[0] if xs else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--acceptance", default="configs/profitability_backtest_matrix_acceptance.json")
    ap.add_argument("--matrix-json", default="")
    ap.add_argument("--output-dir", default="reports")
    ap.add_argument("--write-report", default="")
    args = ap.parse_args(argv)

    acc_path = Path(str(args.acceptance or "").strip() or "configs/profitability_backtest_matrix_acceptance.json").resolve()
    cfg = _load_json(acc_path)
    if not cfg:
        raise SystemExit(f"acceptance config missing/invalid: {acc_path.as_posix()}")

    out_root = Path(str(args.output_dir or "reports")).resolve()
    report_dir = out_root / "backtests"
    matrix_json_raw = str(args.matrix_json or "").strip()
    if matrix_json_raw:
        matrix_path = Path(matrix_json_raw).resolve()
    else:
        matrix_path = _latest_matrix_json(report_dir)
        if matrix_path is None:
            raise SystemExit(f"no matrix json found under: {report_dir.as_posix()}")

    matrix = _load_json(matrix_path)
    parents = matrix.get("parents", [])
    if not isinstance(parents, list):
        raise SystemExit("invalid matrix json: parents not list")

    prefixes = cfg.get("focus_scenarios_prefixes", [])
    if not isinstance(prefixes, list):
        prefixes = []
    prefixes = [str(p) for p in prefixes if str(p)]

    min_pos_ratio = float(cfg.get("min_pos_ratio_each_window", 0.5) or 0.5)
    max_always_neg = int(cfg.get("max_always_negative_symbols", 0) or 0)

    report: dict = {
        "acceptance": str(acc_path).replace("\\", "/"),
        "matrix_json": str(matrix_path).replace("\\", "/"),
        "criteria": {"min_pos_ratio_each_window": min_pos_ratio, "max_always_negative_symbols": max_always_neg, "prefixes": prefixes},
        "scenarios": [],
        "ok": True,
        "reasons": [],
    }

    for p in parents:
        if not isinstance(p, dict):
            continue
        name = str(p.get("scenario") or "")
        if not name:
            continue
        if prefixes and not any(name.startswith(pref) for pref in prefixes):
            continue
        win_pos = p.get("window_pos_ratio", [])
        always_neg = p.get("always_negative_symbols", [])
        if not isinstance(win_pos, list):
            win_pos = []
        if not isinstance(always_neg, list):
            always_neg = []

        ok = True
        for it in win_pos:
            if not isinstance(it, dict):
                continue
            w = str(it.get("segment_window") or "")
            pr = float(it.get("pos_ratio", 0.0) or 0.0)
            if pr < min_pos_ratio:
                ok = False
                report["reasons"].append(f"{name}: pos_ratio_below_{min_pos_ratio} at {w} ({pr:.2f})")
        if len(always_neg) > max_always_neg:
            ok = False
            report["reasons"].append(f"{name}: always_negative_symbols_gt_{max_always_neg} (n={len(always_neg)})")

        report["scenarios"].append({"scenario": name, "ok": bool(ok), "window_pos_ratio": win_pos, "always_negative_symbols": always_neg})
        if not ok:
            report["ok"] = False

    report["reasons"] = sorted(set([str(x) for x in report.get("reasons", []) if str(x)]))

    if str(args.write_report).strip():
        out = Path(str(args.write_report)).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if bool(report["ok"]) else 2


if __name__ == "__main__":
    raise SystemExit(main())

