from __future__ import annotations

import argparse
import csv
import json
import os
import sys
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


def _run_module_main(module_name: str, argv: list[str]) -> int:
    old = list(sys.argv)
    try:
        sys.argv = argv
        mod = __import__(module_name, fromlist=["main"])
        fn = getattr(mod, "main", None)
        if not callable(fn):
            raise SystemExit(f"missing main() in {module_name}")
        try:
            return int(fn() or 0)
        except SystemExit as e:
            code = getattr(e, "code", 2)
            if code is None:
                return 0
            try:
                return int(code)
            except Exception:
                return 2
    finally:
        sys.argv = old


def _to_float(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


def _ci_pick(row: dict, keys: list[str]) -> str:
    m = {str(k).strip().lower(): k for k in (row or {}).keys()}
    for k in keys:
        kk = str(k).strip().lower()
        if kk in m:
            return str((row or {}).get(m[kk], "") or "")
    return ""


def _load_plan_csv(path: Path) -> tuple[list[dict], dict]:
    if not path.exists():
        return [], {"present": False, "path": path.as_posix()}
    try:
        rows = list(csv.DictReader(_read_text(path).splitlines()))
    except Exception:
        return [], {"present": True, "path": path.as_posix(), "error": "csv_read_failed"}
    out: list[dict] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        sym = _ci_pick(r, ["Symbol", "symbol", "SYMBOL"]).strip()
        if not sym:
            continue
        w = _to_float(_ci_pick(r, ["Weight", "weight", "w"]), None)
        notional = _to_float(_ci_pick(r, ["Notional", "notional", "target_notional", "target_notional_usdt"]), None)
        out.append({"symbol": sym, "weight": w, "notional": notional})
    meta = {"present": True, "path": path.as_posix(), "rows": int(len(out))}
    return out, meta


def _hhi(weights: list[float]) -> float | None:
    ws = [float(w) for w in weights if w is not None]
    if not ws:
        return None
    s = sum(ws)
    if abs(s) <= 1e-12:
        return None
    ws = [float(w) / float(s) for w in ws]
    return float(sum(float(w) * float(w) for w in ws))


def _topk(rows: list[dict], k: int) -> list[dict]:
    xs = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        w = r.get("weight", None)
        if w is None:
            continue
        try:
            xs.append((float(w), str(r.get("symbol", "") or "")))
        except Exception:
            continue
    xs.sort(key=lambda x: x[0], reverse=True)
    out = []
    for w, sym in xs[: max(0, int(k))]:
        out.append({"symbol": sym, "weight": float(w)})
    return out


def _resolve_champion_plan(out_root: Path) -> tuple[Path | None, dict]:
    latest_txt = out_root / "execution_plan_latest.txt"
    if latest_txt.exists():
        date = _read_text(latest_txt).strip()
        if date:
            p = out_root / f"execution_plan_{date}.csv"
            if p.exists():
                return p, {"method": "execution_plan_latest_txt", "date": date, "path": p.as_posix()}
    cands = sorted(out_root.glob("execution_plan_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    if cands:
        return cands[0], {"method": "glob_latest", "path": cands[0].as_posix()}
    return None, {"method": "missing"}


def _resolve_challenger_plan(shadow_root: Path) -> tuple[Path | None, dict]:
    rep = _read_json(shadow_root / "plan_publish_report.json")
    p = str(rep.get("stage_execution_plan", "") or "").strip() if isinstance(rep, dict) else ""
    if p:
        pp = Path(p)
        if not pp.is_absolute():
            pp = (shadow_root / pp).resolve()
        if pp.exists():
            return pp, {"method": "plan_publish_report", "path": pp.as_posix()}
    base = shadow_root / "plan_gen" / "stage"
    if base.exists():
        cands = sorted(base.rglob("execution_plan_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
        if cands:
            return cands[0], {"method": "glob_latest_stage", "path": cands[0].as_posix()}
    return None, {"method": "missing"}


def compare_plans(champion_plan: Path, challenger_plan: Path) -> dict:
    champ_rows, champ_meta = _load_plan_csv(champion_plan)
    chall_rows, chall_meta = _load_plan_csv(challenger_plan)

    champ_syms = {str(r.get("symbol", "") or "") for r in champ_rows if str(r.get("symbol", "") or "")}
    chall_syms = {str(r.get("symbol", "") or "") for r in chall_rows if str(r.get("symbol", "") or "")}

    inter = champ_syms & chall_syms
    union = champ_syms | chall_syms
    jacc = (float(len(inter)) / float(len(union))) if union else None

    champ_w = [r.get("weight") for r in champ_rows]
    chall_w = [r.get("weight") for r in chall_rows]
    champ_sum_w = sum(float(w) for w in champ_w if w is not None) if any(w is not None for w in champ_w) else None
    chall_sum_w = sum(float(w) for w in chall_w if w is not None) if any(w is not None for w in chall_w) else None

    return {
        "ts_ms": _now_ms(),
        "champion": {
            **champ_meta,
            "positions": int(len(champ_syms)),
            "sum_weight": float(champ_sum_w) if champ_sum_w is not None else None,
            "hhi": _hhi([float(w) for w in champ_w if w is not None]),
            "top5": _topk(champ_rows, 5),
        },
        "challenger": {
            **chall_meta,
            "positions": int(len(chall_syms)),
            "sum_weight": float(chall_sum_w) if chall_sum_w is not None else None,
            "hhi": _hhi([float(w) for w in chall_w if w is not None]),
            "top5": _topk(chall_rows, 5),
        },
        "overlap": {
            "intersection": int(len(inter)),
            "union": int(len(union)),
            "jaccard": float(jacc) if jacc is not None else None,
            "only_in_champion": sorted(list(champ_syms - chall_syms))[:50],
            "only_in_challenger": sorted(list(chall_syms - champ_syms))[:50],
        },
    }


def _extract_compare_brief(report: dict) -> dict:
    try:
        cmp0 = report.get("compare", {}) if isinstance(report.get("compare", {}), dict) else {}
        ov = cmp0.get("overlap", {}) if isinstance(cmp0.get("overlap", {}), dict) else {}
        ch = cmp0.get("champion", {}) if isinstance(cmp0.get("champion", {}), dict) else {}
        cl = cmp0.get("challenger", {}) if isinstance(cmp0.get("challenger", {}), dict) else {}
        return {
            "jaccard": ov.get("jaccard"),
            "intersection": ov.get("intersection"),
            "union": ov.get("union"),
            "champion_positions": ch.get("positions"),
            "challenger_positions": cl.get("positions"),
            "champion_hhi": ch.get("hhi"),
            "challenger_hhi": cl.get("hhi"),
        }
    except Exception:
        return {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--shadow-dir", default="")
    ap.add_argument("--challenger-screening-cfg", default="")
    ap.add_argument("--whitelist-csv", default="")
    ap.add_argument("--base-alpha-cfg", default="")
    ap.add_argument("--plan-publish-alpha-cfg", default="")
    ap.add_argument("--max-positions", type=int, default=0)
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "/var/lib/quant-sosofl/phase_e_current"
    out_root = Path(out_dir).resolve()

    shadow_dir = str(args.shadow_dir or "").strip()
    if not shadow_dir:
        shadow_dir = (out_root / "shadow_runs" / f"run_{_now_ms()}").as_posix()
    shadow_root = Path(shadow_dir).resolve()
    shadow_root.mkdir(parents=True, exist_ok=True)

    refresh_argv = ["tools/phase_e_strategy_refresh.py", "--output-dir", str(shadow_root)]
    if str(args.whitelist_csv or "").strip():
        refresh_argv += ["--whitelist-csv", str(args.whitelist_csv)]
    if str(args.challenger_screening_cfg or "").strip():
        refresh_argv += ["--screening-cfg", str(args.challenger_screening_cfg)]
    if str(args.base_alpha_cfg or "").strip():
        refresh_argv += ["--base-alpha-cfg", str(args.base_alpha_cfg)]
    if str(args.plan_publish_alpha_cfg or "").strip():
        refresh_argv += ["--plan-publish-alpha-cfg", str(args.plan_publish_alpha_cfg)]
    if int(args.max_positions or 0) > 0:
        refresh_argv += ["--max-positions", str(int(args.max_positions))]
    _run_module_main("tools.phase_e_strategy_refresh", refresh_argv)

    challenger_inputs = {
        "whitelist_csv": (str(args.whitelist_csv).strip() or None),
        "screening_cfg": (str(args.challenger_screening_cfg).strip() or None),
        "base_alpha_cfg": (str(args.base_alpha_cfg).strip() or None),
        "plan_publish_alpha_cfg": (str(args.plan_publish_alpha_cfg).strip() or None),
        "max_positions": (int(args.max_positions) if int(args.max_positions or 0) > 0 else None),
    }

    champ_path, champ_res = _resolve_champion_plan(out_root)
    chall_path, chall_res = _resolve_challenger_plan(shadow_root)
    if champ_path is None or chall_path is None:
        rep = {
            "ts_ms": _now_ms(),
            "ok": False,
            "output_dir": out_root.as_posix(),
            "shadow_dir": shadow_root.as_posix(),
            "champion_resolve": champ_res,
            "challenger_resolve": chall_res,
        }
        _write_json(shadow_root / "shadow_cc_report.json", rep)
        return 2

    rep = {
        "ts_ms": _now_ms(),
        "ok": True,
        "output_dir": out_root.as_posix(),
        "shadow_dir": shadow_root.as_posix(),
        "champion_resolve": champ_res,
        "challenger_resolve": chall_res,
        "challenger_inputs": challenger_inputs,
        "compare": compare_plans(champ_path, chall_path),
        "refs": {
            "champion_plan": champ_path.as_posix(),
            "challenger_plan": chall_path.as_posix(),
            "shadow_cc_report": (shadow_root / "shadow_cc_report.json").as_posix(),
        },
    }
    _write_json(shadow_root / "shadow_cc_report.json", rep)
    _write_json(
        out_root / "shadow_cc_latest.json",
        {
            "ts_ms": int(rep.get("ts_ms", 0) or 0),
            "ok": True,
            "shadow_dir": shadow_root.as_posix(),
            "shadow_cc_report": (shadow_root / "shadow_cc_report.json").as_posix(),
            "challenger_inputs": challenger_inputs,
            "brief": _extract_compare_brief(rep),
        },
    )
    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
