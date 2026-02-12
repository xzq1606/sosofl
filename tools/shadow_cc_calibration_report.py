from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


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


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _percentile(xs: list[float], p: float) -> float | None:
    vals = [float(x) for x in xs if x is not None]
    if not vals:
        return None
    vals.sort()
    q = max(0.0, min(1.0, float(p)))
    if len(vals) == 1:
        return float(vals[0])
    idx = q * float(len(vals) - 1)
    lo = int(idx)
    hi = min(len(vals) - 1, lo + 1)
    frac = float(idx - lo)
    return (float(vals[lo]) * (1.0 - frac)) + (float(vals[hi]) * frac)


def _safe_float(x: object) -> float | None:
    if x is None:
        return None
    try:
        return float(x)
    except Exception:
        return None


def _safe_int(x: object) -> int | None:
    if x is None:
        return None
    try:
        return int(float(x))
    except Exception:
        return None


def _extract_metrics(report: dict) -> dict:
    cmp0 = report.get("compare", {}) if isinstance(report.get("compare", {}), dict) else {}
    ov = cmp0.get("overlap", {}) if isinstance(cmp0.get("overlap", {}), dict) else {}
    ch = cmp0.get("champion", {}) if isinstance(cmp0.get("champion", {}), dict) else {}
    cl = cmp0.get("challenger", {}) if isinstance(cmp0.get("challenger", {}), dict) else {}
    j = _safe_float(ov.get("jaccard", None))
    ch_hhi = _safe_float(ch.get("hhi", None))
    cl_hhi = _safe_float(cl.get("hhi", None))
    ch_pos = _safe_int(ch.get("positions", None))
    cl_pos = _safe_int(cl.get("positions", None))
    hhi_delta = abs(float(cl_hhi) - float(ch_hhi)) if (ch_hhi is not None and cl_hhi is not None) else None
    pos_delta = abs(int(cl_pos) - int(ch_pos)) if (ch_pos is not None and cl_pos is not None) else None
    return {"jaccard": j, "hhi_delta": hhi_delta, "positions_delta": pos_delta}


def _iter_shadow_reports(out_root: Path, *, max_reports: int) -> list[dict]:
    base = out_root / "shadow_runs"
    if not base.exists():
        return []
    cands = sorted(base.rglob("shadow_cc_report.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    out: list[dict] = []
    for p in cands[: max(1, int(max_reports))]:
        r = _read_json(p)
        if isinstance(r, dict) and r:
            r["_path"] = p.as_posix()
            out.append(r)
    return out


def build_report(output_dir: str, *, max_reports: int = 200, cfg_path: str = "configs/shadow_cc_gate_policy.json") -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    reports = _iter_shadow_reports(out_root, max_reports=int(max_reports))
    rows = []
    jacc = []
    hhi_d = []
    pos_d = []
    for r in reports:
        m = _extract_metrics(r)
        rows.append({"path": r.get("_path"), **m})
        if m.get("jaccard") is not None:
            jacc.append(float(m["jaccard"]))
        if m.get("hhi_delta") is not None:
            hhi_d.append(float(m["hhi_delta"]))
        if m.get("positions_delta") is not None:
            pos_d.append(float(m["positions_delta"]))

    stats = {
        "n_reports": int(len(reports)),
        "jaccard": {"p10": _percentile(jacc, 0.10), "p25": _percentile(jacc, 0.25), "p50": _percentile(jacc, 0.50), "p75": _percentile(jacc, 0.75)},
        "hhi_delta": {"p50": _percentile(hhi_d, 0.50), "p75": _percentile(hhi_d, 0.75), "p90": _percentile(hhi_d, 0.90), "p97": _percentile(hhi_d, 0.97)},
        "positions_delta": {"p50": _percentile(pos_d, 0.50), "p75": _percentile(pos_d, 0.75), "p90": _percentile(pos_d, 0.90), "p97": _percentile(pos_d, 0.97)},
    }

    sug = {}
    if stats["jaccard"]["p25"] is not None:
        sug["min_jaccard_go"] = float(stats["jaccard"]["p25"])
    if stats["jaccard"]["p10"] is not None:
        sug["min_jaccard_caution"] = float(stats["jaccard"]["p10"])
    if stats["hhi_delta"]["p90"] is not None:
        sug["max_hhi_delta_caution"] = float(stats["hhi_delta"]["p90"])
    if stats["hhi_delta"]["p97"] is not None:
        sug["max_hhi_delta_no_go"] = float(stats["hhi_delta"]["p97"])
    if stats["positions_delta"]["p97"] is not None:
        sug["max_positions_delta_no_go"] = int(round(float(stats["positions_delta"]["p97"])))

    return {
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve().as_posix()),
        "cfg_current": cfg if isinstance(cfg, dict) else {},
        "stats": stats,
        "suggested_gate_policy": sug,
        "samples": rows[:20],
    }


def _render_md(rep: dict) -> str:
    s = rep.get("stats", {}) if isinstance(rep.get("stats", {}), dict) else {}
    sug = rep.get("suggested_gate_policy", {}) if isinstance(rep.get("suggested_gate_policy", {}), dict) else {}
    j = s.get("jaccard", {}) if isinstance(s.get("jaccard", {}), dict) else {}
    h = s.get("hhi_delta", {}) if isinstance(s.get("hhi_delta", {}), dict) else {}
    p = s.get("positions_delta", {}) if isinstance(s.get("positions_delta", {}), dict) else {}
    lines = []
    lines.append("# shadow_cc 校准报告")
    lines.append("")
    lines.append(f"- n_reports: {int(s.get('n_reports', 0) or 0)}")
    lines.append("")
    lines.append("## 分位数")
    lines.append("")
    lines.append(f"- jaccard: p10={j.get('p10')} p25={j.get('p25')} p50={j.get('p50')} p75={j.get('p75')}")
    lines.append(f"- hhi_delta: p50={h.get('p50')} p75={h.get('p75')} p90={h.get('p90')} p97={h.get('p97')}")
    lines.append(f"- positions_delta: p50={p.get('p50')} p75={p.get('p75')} p90={p.get('p90')} p97={p.get('p97')}")
    lines.append("")
    lines.append("## 建议阈值（仅供人工更新 policy）")
    lines.append("")
    for k in sorted(sug.keys()):
        lines.append(f"- {k}: {sug.get(k)}")
    lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--max-reports", type=int, default=200)
    ap.add_argument("--cfg", default="configs/shadow_cc_gate_policy.json")
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "/var/lib/quant-sosofl/phase_e_current"
    rep = build_report(out_dir, max_reports=int(args.max_reports), cfg_path=str(args.cfg))
    if bool(args.write_report):
        out_root = Path(out_dir).resolve()
        _write_json(out_root / "shadow_cc_calibration_report.json", rep)
        (out_root / "shadow_cc_calibration_summary.md").write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
