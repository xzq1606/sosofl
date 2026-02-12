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
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _safe_float(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


def _safe_int(x: object, default: int | None = None) -> int | None:
    if x is None:
        return default
    try:
        return int(x)
    except Exception:
        return default


def _read_symbol_csv(path: Path) -> list[str]:
    if not path.exists():
        return []
    try:
        rows = list(csv.DictReader(path.read_text(encoding="utf-8", errors="ignore").splitlines()))
    except Exception:
        return []
    out: list[str] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        sym = str(r.get("Symbol", "") or "").strip()
        if sym:
            out.append(sym)
    return out


def _write_symbol_csv(path: Path, symbols: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["Symbol"]
    for s in symbols:
        v = str(s or "").strip()
        if v:
            lines.append(v)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def _read_candidates(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8", errors="ignore", newline="") as f:
            rows = list(csv.DictReader(f))
            return [r for r in rows if isinstance(r, dict)]
    except Exception:
        return []


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _blacklist_primary_key(reasons: list[str]) -> str | None:
    for r in reasons:
        if str(r).startswith("pump_fade_no_go_reason:"):
            return "pump_fade_no_go_reason"
    for k in ["not_eligible", "funding_pay_rate_abs_too_high", "cost_bps_roundtrip_too_high"]:
        if k in reasons:
            return k
    return None


def _load_blacklist_state(path: Path) -> dict:
    obj = _read_json(path)
    if not isinstance(obj, dict):
        return {"schema": "universe_governance_blacklist_v1", "entries": {}}
    ent = obj.get("entries", {})
    if not isinstance(ent, dict):
        ent = {}
    return {"schema": obj.get("schema", "universe_governance_blacklist_v1"), "entries": ent}


def _prune_blacklist(entries: dict, now_ms: int) -> tuple[dict, int]:
    kept: dict = {}
    pruned = 0
    for sym, v in (entries or {}).items():
        if not isinstance(v, dict):
            pruned += 1
            continue
        until = v.get("until_ts_ms", None)
        try:
            until_ms = int(until) if until is not None else 0
        except Exception:
            until_ms = 0
        if until_ms and until_ms > int(now_ms):
            kept[str(sym)] = v
        else:
            pruned += 1
    return kept, int(pruned)


def _ttl_for_reason(cfg: dict, primary_key: str | None) -> int:
    ttl_cfg = cfg.get("blacklist_ttl", {}) if isinstance(cfg.get("blacklist_ttl", {}), dict) else {}
    default_ttl = int(ttl_cfg.get("ttl_sec_default", 21600) or 21600)
    by = ttl_cfg.get("ttl_sec_by_reason", {}) if isinstance(ttl_cfg.get("ttl_sec_by_reason", {}), dict) else {}
    if primary_key and primary_key in by:
        try:
            return int(by.get(primary_key) or default_ttl)
        except Exception:
            return int(default_ttl)
    return int(default_ttl)


def _canon_symbol(sym: str) -> str:
    s = str(sym or "").strip()
    if not s:
        return ""
    if "/" in s:
        return s
    u = s.upper()
    if u.endswith("USDT") and len(u) > 4:
        return f"{u[:-4]}/USDT"
    return s


def _norm_symbol(sym: str) -> str:
    s = _canon_symbol(sym)
    return s.replace("/", "").upper()


def build_report(*, output_dir: Path, cfg_path: str, whitelist_csv: str, candidates_csv: str) -> dict:
    out_root = Path(output_dir).resolve()
    now_ms = _now_ms()
    cfg = _read_json(Path(str(cfg_path)).resolve()) if str(cfg_path or "").strip() else {}

    enforce_whitelist = bool(cfg.get("enforce_whitelist", True))
    max_positions = int(cfg.get("max_positions", 10) or 10)
    min_positions = int(cfg.get("min_positions", 3) or 3)
    max_cost_bps_roundtrip = _safe_float(cfg.get("max_cost_bps_roundtrip", 15.0), 15.0)
    max_abs_funding_pay_rate = _safe_float(cfg.get("max_abs_funding_pay_rate", 0.00025), 0.00025)
    min_edge_score = _safe_float(cfg.get("min_edge_score", None), None)

    wl_path = (out_root / whitelist_csv) if not Path(str(whitelist_csv)).is_absolute() else Path(str(whitelist_csv))
    cand_path = (out_root / candidates_csv) if not Path(str(candidates_csv)).is_absolute() else Path(str(candidates_csv))

    base_map: dict[str, str] = {}
    base_set: set[str] = set()
    if enforce_whitelist:
        base_symbols = _read_symbol_csv(wl_path)
        for s in base_symbols:
            raw = str(s).strip()
            if not raw:
                continue
            base_map[_norm_symbol(raw)] = _canon_symbol(raw)
        base_set = set(base_map.keys())

    ttl_cfg = cfg.get("blacklist_ttl", {}) if isinstance(cfg.get("blacklist_ttl", {}), dict) else {}
    bl_enabled = bool(ttl_cfg.get("enabled", False))
    bl_state_file = str(ttl_cfg.get("state_file", "universe_governance_blacklist.json") or "universe_governance_blacklist.json")
    bl_state_path = (out_root / bl_state_file) if not Path(bl_state_file).is_absolute() else Path(bl_state_file)
    bl_reasons = ttl_cfg.get("reasons_to_blacklist", []) if isinstance(ttl_cfg.get("reasons_to_blacklist", []), list) else []
    bl_reasons_set = {str(x) for x in bl_reasons if str(x)}
    release_good_streak = int(ttl_cfg.get("release_good_streak", 2) or 2)
    max_entries = int(ttl_cfg.get("max_entries", 500) or 500)

    bl_state = _load_blacklist_state(bl_state_path) if bl_enabled else {"schema": "universe_governance_blacklist_v1", "entries": {}}
    bl_entries, pruned = _prune_blacklist(bl_state.get("entries", {}), now_ms) if bl_enabled else ({}, 0)
    bl_added = 0
    bl_extended = 0
    bl_released = 0
    bl_blocked = 0

    cand_rows = _read_candidates(cand_path)
    scored: list[dict] = []
    excluded: list[dict] = []
    for r in cand_rows:
        sym_raw = str(r.get("symbol", "") or "").strip()
        sym = _canon_symbol(sym_raw)
        sym_norm = _norm_symbol(sym_raw)
        if not sym_raw:
            continue
        if base_set and sym_norm not in base_set:
            continue
        if base_set:
            sym = base_map.get(sym_norm, sym)
        eligible = _safe_int(r.get("pump_fade_eligible", None), 0) == 1
        edge = _safe_float(r.get("edge_score", None), None)
        cost = _safe_float(r.get("cost_bps_roundtrip", None), None)
        fpr = _safe_float(r.get("funding_pay_rate", None), None)
        no_go_reason = str(r.get("pump_fade_no_go_reason", "") or "").strip()

        reasons: list[str] = []
        if not eligible:
            reasons.append("not_eligible")
        if max_cost_bps_roundtrip is not None and cost is not None and float(cost) > float(max_cost_bps_roundtrip):
            reasons.append("cost_bps_roundtrip_too_high")
        if max_abs_funding_pay_rate is not None and fpr is not None and abs(float(fpr)) > float(max_abs_funding_pay_rate):
            reasons.append("funding_pay_rate_abs_too_high")
        if min_edge_score is not None and edge is not None and float(edge) < float(min_edge_score):
            reasons.append("edge_score_too_low")
        if no_go_reason:
            reasons.append(f"pump_fade_no_go_reason:{no_go_reason}")

        row = {"symbol": sym, "symbol_raw": sym_raw, "edge_score": edge, "cost_bps_roundtrip": cost, "funding_pay_rate": fpr}
        primary_key = _blacklist_primary_key(reasons)
        if bl_enabled and sym in bl_entries:
            ent = bl_entries.get(sym, {}) if isinstance(bl_entries.get(sym, {}), dict) else {}
            ent_until = ent.get("until_ts_ms", None)
            try:
                ent_until = int(ent_until) if ent_until is not None else 0
            except Exception:
                ent_until = 0
            if ent_until and ent_until > int(now_ms):
                if not reasons:
                    gs = ent.get("good_streak", 0)
                    try:
                        gs = int(gs) + 1
                    except Exception:
                        gs = 1
                    if gs >= int(release_good_streak):
                        bl_entries.pop(sym, None)
                        bl_released += 1
                    else:
                        ent["good_streak"] = int(gs)
                        ent["last_ts_ms"] = int(now_ms)
                        bl_entries[sym] = ent
                        bl_blocked += 1
                        excluded.append({**row, "reasons": ["blacklisted_ttl"]})
                        continue
                else:
                    ent["good_streak"] = 0
                    ent["last_ts_ms"] = int(now_ms)
                    if primary_key and primary_key in bl_reasons_set:
                        ent["reason"] = primary_key
                        ent["until_ts_ms"] = int(now_ms) + int(_ttl_for_reason(cfg, primary_key)) * 1000
                        bl_extended += 1
                    bl_entries[sym] = ent

        if reasons:
            if bl_enabled and primary_key and primary_key in bl_reasons_set:
                if sym not in bl_entries and len(bl_entries) < int(max_entries):
                    bl_entries[sym] = {
                        "added_ts_ms": int(now_ms),
                        "last_ts_ms": int(now_ms),
                        "until_ts_ms": int(now_ms) + int(_ttl_for_reason(cfg, primary_key)) * 1000,
                        "reason": primary_key,
                        "good_streak": 0,
                    }
                    bl_added += 1
            excluded.append({**row, "reasons": reasons})
            continue
        scored.append(row)

    scored.sort(key=lambda x: float(x.get("edge_score") or 0.0), reverse=True)
    selected = [str(x.get("symbol")) for x in scored[: max(0, int(max_positions))] if str(x.get("symbol") or "").strip()]
    if len(selected) < int(min_positions) and scored:
        selected = [str(x.get("symbol")) for x in scored[: max(int(min_positions), len(selected))] if str(x.get("symbol") or "").strip()]

    ok = len(selected) >= max(1, int(min_positions))
    reasons = []
    if enforce_whitelist and not wl_path.exists():
        reasons.append("missing_whitelist_csv")
    if not cand_path.exists():
        reasons.append("missing_candidates_csv")
    if not ok:
        reasons.append(f"insufficient_selected_symbols n={len(selected)} need>={int(min_positions)}")

    out_csv = out_root / "universe_governance_whitelist.csv"
    _write_symbol_csv(out_csv, selected)

    if bl_enabled:
        _write_json(
            bl_state_path,
            {
                "schema": "universe_governance_blacklist_v1",
                "ts_ms": int(now_ms),
                "output_dir": out_root.as_posix(),
                "entries": bl_entries,
            },
        )

    suggested_actions: list[dict] = []
    if not ok:
        suggested_actions.append(
            {
                "action": "DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO",
                "reason": "universe_governance:INSUFFICIENT_SYMBOLS",
                "detail": reasons[:10],
                "ref": (out_root / "universe_governance_report.json").as_posix(),
            }
        )

    return {
        "ts_ms": int(now_ms),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "ok": bool(ok) and not reasons,
        "reasons": reasons,
        "inputs": {
            "whitelist_csv": wl_path.as_posix(),
            "candidates_csv": cand_path.as_posix(),
            "max_positions": int(max_positions),
            "min_positions": int(min_positions),
            "max_cost_bps_roundtrip": max_cost_bps_roundtrip,
            "max_abs_funding_pay_rate": max_abs_funding_pay_rate,
            "min_edge_score": min_edge_score,
            "blacklist_ttl": {
                "enabled": bool(bl_enabled),
                "state_file": bl_state_path.as_posix(),
                "release_good_streak": int(release_good_streak),
                "max_entries": int(max_entries),
            },
        },
        "output": {"governed_whitelist_csv": out_csv.as_posix(), "selected": int(len(selected))},
        "selected": selected[:50],
        "excluded_top": excluded[:50],
        "blacklist_ttl": {
            "enabled": bool(bl_enabled),
            "state_file": bl_state_path.as_posix(),
            "entries": int(len(bl_entries)) if bl_enabled else 0,
            "pruned": int(pruned),
            "added": int(bl_added),
            "extended": int(bl_extended),
            "released": int(bl_released),
            "blocked": int(bl_blocked),
        },
        "suggested_actions": suggested_actions,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default=os.environ.get("OUTPUT_DIR", "reports"))
    ap.add_argument("--cfg", default="configs/universe_governance_policy.json")
    ap.add_argument("--whitelist-csv", default="configs/whitelists/universe_active.csv")
    ap.add_argument("--candidates-csv", default="pump_fade_canary.csv")
    ap.add_argument("--write-report", action="store_true")
    args = ap.parse_args(argv)

    out_root = Path(str(args.output_dir)).resolve()
    rep = build_report(
        output_dir=out_root,
        cfg_path=str(args.cfg),
        whitelist_csv=str(args.whitelist_csv),
        candidates_csv=str(args.candidates_csv),
    )
    if bool(args.write_report):
        p = out_root / "universe_governance_report.json"
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())
