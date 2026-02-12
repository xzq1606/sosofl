from __future__ import annotations

import argparse
import json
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


def _to_float(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


def _to_int(x: object, default: int | None = None) -> int | None:
    if x is None:
        return default
    try:
        return int(float(x))
    except Exception:
        return default


def build_report(output_dir: str, cfg_path: str = "configs/shadow_cc_gate_policy.json") -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())

    max_age_sec = int(cfg.get("max_age_sec", 6 * 3600) or 6 * 3600)
    min_jaccard_go = _to_float(cfg.get("min_jaccard_go", 0.55), 0.55) or 0.55
    min_jaccard_caution = _to_float(cfg.get("min_jaccard_caution", 0.40), 0.40) or 0.40
    max_hhi_delta_caution = _to_float(cfg.get("max_hhi_delta_caution", 0.08), 0.08) or 0.08
    max_hhi_delta_no_go = _to_float(cfg.get("max_hhi_delta_no_go", 0.15), 0.15) or 0.15
    max_positions_delta_no_go = int(cfg.get("max_positions_delta_no_go", 6) or 6)

    latest_path = out_root / "shadow_cc_latest.json"
    latest = _read_json(latest_path)

    reasons: list[str] = []
    tier = "GO"
    ok: bool | None = True

    ts_ms = _to_int(latest.get("ts_ms", None), None)
    if not latest_path.exists():
        ok = None
        tier = "SKIP"
        reasons.append("missing_shadow_cc_latest")
    elif not isinstance(latest, dict) or not latest:
        ok = None
        tier = "SKIP"
        reasons.append("corrupt_shadow_cc_latest")
    elif ts_ms is None or ts_ms <= 0:
        ok = None
        tier = "SKIP"
        reasons.append("missing_ts_ms")
    else:
        age_sec = int(max(0, (_now_ms() - int(ts_ms)) // 1000))
        if age_sec > int(max_age_sec):
            ok = None
            tier = "SKIP"
            reasons.append(f"stale_age_sec={age_sec} cap={int(max_age_sec)}")

    brief = latest.get("brief", {}) if isinstance(latest, dict) else {}
    jacc = _to_float((brief.get("jaccard") if isinstance(brief, dict) else None), None)
    ch_hhi = _to_float((brief.get("champion_hhi") if isinstance(brief, dict) else None), None)
    cl_hhi = _to_float((brief.get("challenger_hhi") if isinstance(brief, dict) else None), None)
    ch_pos = _to_int((brief.get("champion_positions") if isinstance(brief, dict) else None), None)
    cl_pos = _to_int((brief.get("challenger_positions") if isinstance(brief, dict) else None), None)

    if ok is not True:
        return {
            "ts_ms": _now_ms(),
            "ok": ok,
            "tier": tier,
            "output_dir": out_root.as_posix(),
            "cfg_path": str(Path(str(cfg_path)).resolve().as_posix()),
            "reasons": reasons[:20],
            "refs": {"shadow_cc_latest": (latest_path.as_posix() if latest_path.exists() else None)},
        }

    hhi_delta = None
    if ch_hhi is not None and cl_hhi is not None:
        hhi_delta = abs(float(cl_hhi) - float(ch_hhi))
    pos_delta = None
    if ch_pos is not None and cl_pos is not None:
        pos_delta = abs(int(cl_pos) - int(ch_pos))

    if jacc is None:
        tier = "CAUTION"
        reasons.append("missing_jaccard")
    else:
        if float(jacc) < float(min_jaccard_caution):
            tier = "NO_GO"
            reasons.append(f"jaccard={float(jacc):.3f} < {float(min_jaccard_caution):.3f}")
        elif float(jacc) < float(min_jaccard_go):
            tier = "CAUTION"
            reasons.append(f"jaccard={float(jacc):.3f} < {float(min_jaccard_go):.3f}")

    if hhi_delta is not None:
        if float(hhi_delta) > float(max_hhi_delta_no_go):
            tier = "NO_GO"
            reasons.append(f"hhi_delta={float(hhi_delta):.3f} > {float(max_hhi_delta_no_go):.3f}")
        elif float(hhi_delta) > float(max_hhi_delta_caution) and tier != "NO_GO":
            tier = "CAUTION"
            reasons.append(f"hhi_delta={float(hhi_delta):.3f} > {float(max_hhi_delta_caution):.3f}")

    if pos_delta is not None and int(pos_delta) > int(max_positions_delta_no_go):
        tier = "NO_GO"
        reasons.append(f"positions_delta={int(pos_delta)} > {int(max_positions_delta_no_go)}")

    ok_out = tier != "NO_GO"

    return {
        "ts_ms": _now_ms(),
        "ok": bool(ok_out),
        "tier": tier,
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve().as_posix()),
        "metrics": {
            "jaccard": jacc,
            "champion_hhi": ch_hhi,
            "challenger_hhi": cl_hhi,
            "hhi_delta": hhi_delta,
            "champion_positions": ch_pos,
            "challenger_positions": cl_pos,
            "positions_delta": pos_delta,
        },
        "thresholds": {
            "min_jaccard_go": float(min_jaccard_go),
            "min_jaccard_caution": float(min_jaccard_caution),
            "max_hhi_delta_caution": float(max_hhi_delta_caution),
            "max_hhi_delta_no_go": float(max_hhi_delta_no_go),
            "max_positions_delta_no_go": int(max_positions_delta_no_go),
            "max_age_sec": int(max_age_sec),
        },
        "reasons": reasons[:20],
        "refs": {"shadow_cc_latest": latest_path.as_posix()},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/shadow_cc_gate_policy.json")
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip()
    if not out_dir:
        import os

        out_dir = str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "/var/lib/quant-sosofl/phase_e_current"

    rep = build_report(out_dir, cfg_path=str(args.cfg))
    if bool(args.write_report):
        _write_json(Path(out_dir).resolve() / "shadow_cc_gate_report.json", rep)
    print(json.dumps(rep, ensure_ascii=False))
    if rep.get("tier") == "NO_GO":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

