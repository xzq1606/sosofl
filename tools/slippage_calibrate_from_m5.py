import argparse
import json
from pathlib import Path


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8", errors="ignore") or "{}")


def _write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _find_m5_report(output_dir: Path) -> Path | None:
    p = output_dir / "m5_exec_quality_report.json"
    if p.exists():
        return p
    for cand in output_dir.rglob("m5_exec_quality_report.json"):
        return cand
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--m5-report", default="")
    ap.add_argument("--assumed-taker-slippage-bps", type=float, default=2.0)
    ap.add_argument("--write-report", default="")
    args = ap.parse_args(argv)

    if str(args.m5_report).strip():
        m5_path = Path(args.m5_report).resolve()
    else:
        try:
            from tools.runtime_env import get_output_dir

            out = str(args.output_dir).strip() or str(get_output_dir())
        except Exception:
            import os

            out = str(args.output_dir).strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports")
        m5_path = _find_m5_report(Path(out).resolve())

    if m5_path is None or not m5_path.exists():
        raise SystemExit("m5_exec_quality_report.json not found (pass --m5-report or --output-dir)")

    rep = _read_json(m5_path)
    slip = rep.get("adverse_slippage_bps") if isinstance(rep, dict) else {}
    if not isinstance(slip, dict):
        slip = {}
    mf = rep.get("maker_fill") if isinstance(rep, dict) else {}
    if not isinstance(mf, dict):
        mf = {}

    mean = float(slip.get("mean", 0.0) or 0.0)
    p50 = float(slip.get("p50", 0.0) or 0.0)
    p90 = float(slip.get("p90", 0.0) or 0.0)
    mx = float(slip.get("max", 0.0) or 0.0)
    assumed = float(args.assumed_taker_slippage_bps)
    rec_taker_slip = max(assumed, p90)
    rec_slip_add = max(0.0, p90 - assumed)
    maker_ratio = float(mf.get("maker_ratio", 0.0) or 0.0)
    rec_base_maker_fill = max(0.0, min(1.0, maker_ratio))

    out = {
        "m5_report": str(m5_path).replace("\\", "/"),
        "adverse_slippage_bps": {"mean": mean, "p50": p50, "p90": p90, "max": mx},
        "assumed_taker_slippage_bps": assumed,
        "recommended": {
            "taker_slippage_bps": rec_taker_slip,
            "slippage_bps_add": rec_slip_add,
            "base_maker_fill_ratio_dynamic": rec_base_maker_fill,
            "env": {
                "EXPECTED_ADVERSE_SLIPPAGE_BPS_MEAN": mean,
                "EXPECTED_MAKER_RATIO": rec_base_maker_fill,
                "COST_STRESS_SLIPPAGE_BPS": rec_slip_add,
            },
            "trendshort_backtest_flags": (
                f"--taker-slippage-bps {rec_taker_slip:.4f} "
                f"--base-maker-fill-ratio {rec_base_maker_fill:.4f} "
                "--slippage-bps-add 0"
            ),
        },
    }

    if str(args.write_report).strip():
        p = Path(args.write_report).resolve()
        _write_json(p, out)

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
