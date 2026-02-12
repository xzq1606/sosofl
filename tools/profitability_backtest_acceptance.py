import argparse
import json
from pathlib import Path


def _load_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore") or "{}")
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _latest_report_json(report_dir: Path) -> Path | None:
    if not report_dir.exists():
        return None
    xs = sorted(report_dir.glob("profitability_feasibility_report_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return xs[0] if xs else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--acceptance", default="configs/profitability_backtest_acceptance.json")
    ap.add_argument("--report-json", default="")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--write-report", default="")
    args = ap.parse_args(argv)

    try:
        from tools.profitability_backtest_runner import _evaluate_acceptance, _load_json_safe
    except Exception:
        raise SystemExit("failed to import tools.profitability_backtest_runner")

    acc_path = Path(str(args.acceptance or "").strip() or "configs/profitability_backtest_acceptance.json").resolve()
    acc_cfg = _load_json_safe(acc_path)
    if not acc_cfg:
        raise SystemExit(f"acceptance config missing/invalid: {acc_path.as_posix()}")

    report_path = str(args.report_json or "").strip()
    if report_path:
        rep_json = Path(report_path).resolve()
    else:
        out_dir = str(args.output_dir or "").strip()
        if not out_dir:
            out_dir = str(Path(__file__).resolve().parents[1] / "reports")
        report_dir = (Path(out_dir).resolve() / "backtests").resolve()
        rep_json = _latest_report_json(report_dir)
        if rep_json is None:
            raise SystemExit(f"no report json found under: {report_dir.as_posix()}")

    rep = _load_json(rep_json)
    results = rep.get("results", []) if isinstance(rep.get("results"), list) else []
    segmented_90d = rep.get("segmented_90d", {}) if isinstance(rep.get("segmented_90d"), dict) else {}
    eval_report = _evaluate_acceptance(
        results=results,
        segmented_90d=segmented_90d,
        cfg={"acceptance": str(acc_path).replace("\\", "/"), **acc_cfg},
    )
    eval_report["report_json"] = str(rep_json).replace("\\", "/")

    if str(args.write_report).strip():
        out = Path(str(args.write_report)).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(eval_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(eval_report, ensure_ascii=False, indent=2))
    return 0 if bool(eval_report.get("ok")) else 2


if __name__ == "__main__":
    raise SystemExit(main())

