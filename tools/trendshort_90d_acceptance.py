import argparse
import json
from pathlib import Path


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8", errors="ignore") or "{}")


def _pick_summaries(bundle: dict) -> list[dict]:
    out = bundle.get("summaries")
    if isinstance(out, list):
        return [x for x in out if isinstance(x, dict)]
    return []


def _aggregate_mean_return(bundle: dict) -> float:
    try:
        agg = bundle.get("aggregate", {}) if isinstance(bundle.get("aggregate", {}), dict) else {}
        return float(agg.get("mean_return_pct", 0.0) or 0.0)
    except Exception:
        return 0.0


def _check_one(summary: dict, min_return_pct: float, max_dd_abs: float) -> tuple[bool, dict]:
    ret = float(summary.get("Net ReturnPct", 0.0) or 0.0)
    dd = float(summary.get("Max Drawdown", 0.0) or 0.0)
    ok = (ret >= float(min_return_pct)) and (abs(dd) <= float(max_dd_abs))
    return ok, {"net_return_pct": ret, "max_drawdown": dd}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--acceptance", default="configs/trendshort_90d_acceptance.json")
    ap.add_argument("--baseline-bundle", required=True)
    ap.add_argument("--stress-bundle", default="")
    ap.add_argument("--write-report", default="")
    args = ap.parse_args(argv)

    cfg = _read_json(Path(args.acceptance).resolve())
    mode = str(cfg.get("mode", "by_symbol") or "by_symbol").strip().lower()
    base_cfg = cfg.get("baseline") or {}
    stress_cfg = cfg.get("stress") or {}

    base_bundle = _read_json(Path(args.baseline_bundle).resolve())
    stress_bundle = _read_json(Path(args.stress_bundle).resolve()) if str(args.stress_bundle).strip() else None

    report: dict = {
        "acceptance": str(Path(args.acceptance).resolve()).replace("\\", "/"),
        "baseline_bundle": str(Path(args.baseline_bundle).resolve()).replace("\\", "/"),
        "stress_bundle": str(Path(args.stress_bundle).resolve()).replace("\\", "/") if stress_bundle is not None else "",
        "mode": mode,
        "criteria": {"baseline": base_cfg, "stress": stress_cfg},
        "baseline": {"ok": True, "by_symbol": []},
        "stress": {"ok": True, "by_symbol": []},
        "ok": True,
    }

    base_min_ret = float(base_cfg.get("min_return_pct", 0.0) or 0.0)
    base_max_dd = float(base_cfg.get("max_drawdown_abs", 0.05) or 0.05)
    if mode == "aggregate":
        mean_ret = _aggregate_mean_return(base_bundle)
        report["baseline"]["aggregate"] = {"mean_return_pct": mean_ret}
        report["baseline"]["ok"] = bool(mean_ret >= float(base_min_ret))
    else:
        for s in _pick_summaries(base_bundle):
            ok, stats = _check_one(s, base_min_ret, base_max_dd)
            sym = str(s.get("symbol") or s.get("Symbol") or "")
            report["baseline"]["by_symbol"].append({"symbol": sym, "ok": ok, **stats})
            if not ok:
                report["baseline"]["ok"] = False

    if stress_bundle is not None:
        stress_min_ret = float(stress_cfg.get("min_return_pct", -0.01) or -0.01)
        if mode == "aggregate":
            mean_ret = _aggregate_mean_return(stress_bundle)
            report["stress"]["aggregate"] = {"mean_return_pct": mean_ret}
            report["stress"]["ok"] = bool(mean_ret >= float(stress_min_ret))
        else:
            stress_max_dd = float(base_cfg.get("max_drawdown_abs", 0.05) or 0.05)
            for s in _pick_summaries(stress_bundle):
                ok, stats = _check_one(s, stress_min_ret, stress_max_dd)
                sym = str(s.get("symbol") or s.get("Symbol") or "")
                report["stress"]["by_symbol"].append({"symbol": sym, "ok": ok, **stats})
                if not ok:
                    report["stress"]["ok"] = False

    report["ok"] = bool(report["baseline"]["ok"]) and (bool(report["stress"]["ok"]) if stress_bundle is not None else True)

    if str(args.write_report).strip():
        out = Path(args.write_report).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if bool(report["ok"]) else 2


if __name__ == "__main__":
    raise SystemExit(main())
