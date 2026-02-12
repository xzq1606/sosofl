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


def _run_module_main(module_name: str, argv: list[str]) -> int:
    old = list(sys.argv)
    try:
        sys.argv = argv
        mod = __import__(module_name, fromlist=["main"])
        fn = getattr(mod, "main", None)
        if not callable(fn):
            raise SystemExit(f"missing main() in {module_name}")
        fn()
        return 0
    except SystemExit as e:
        code = getattr(e, "code", None)
        if code is None:
            return 0
        if isinstance(code, int):
            return int(code)
        return 1
    finally:
        sys.argv = old


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _resolve_path(value: str, *, out_root: Path) -> str:
    s = str(value or "").strip()
    if not s:
        return s
    p = Path(s)
    if p.is_absolute():
        return str(p)
    p_out = (out_root / p).resolve()
    if p_out.exists():
        return str(p_out)
    p_repo = (_repo_root() / p).resolve()
    if p_repo.exists():
        return str(p_repo)
    return s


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


def _ensure_whitelist_from_candidates(*, out_root: Path, candidates_csv: str, out_name: str) -> str:
    cand_path = Path(str(candidates_csv))
    if not cand_path.is_absolute():
        cand_path = (out_root / cand_path).resolve()
    out_path = (out_root / out_name).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[str] = []
    if cand_path.exists():
        with cand_path.open("r", encoding="utf-8", newline="") as f:
            rd = csv.DictReader(f)
            for r in rd:
                sym = _canon_symbol(str(r.get("symbol", "") or ""))
                if not sym:
                    continue
                eligible_raw = str(r.get("pump_fade_eligible", "") or "").strip()
                if eligible_raw and eligible_raw not in {"1", "true", "True", "TRUE"}:
                    continue
                rows.append(sym)
    rows = sorted(set(rows))
    out_path.write_text("Symbol\n" + "".join(f"{s}\n" for s in rows), encoding="utf-8")
    return out_path.as_posix()


def _tier_rank(tier: str) -> int:
    t = str(tier or "").strip().upper()
    if t == "GO":
        return 2
    if t == "CAUTION":
        return 1
    if t == "NO_GO":
        return 0
    return -1


def _write_refresh_failure(out_root: Path, rep: dict) -> None:
    try:
        (out_root / "strategy_refresh_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        with (out_root / "strategy_refresh_events.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(rep, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _as_abs_posix(p: str) -> str:
    try:
        return Path(str(p)).resolve().as_posix()
    except Exception:
        return str(p or "")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--whitelist-csv", default="configs/whitelists/universe_active.csv")
    ap.add_argument("--universe-governance-cfg", default="configs/universe_governance_policy.json")
    ap.add_argument("--universe-governance-candidates", default="pump_fade_canary.csv")
    ap.add_argument("--govern-universe", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--screening-cfg", default="configs/strategy_screening_policy.json")
    ap.add_argument("--base-alpha-cfg", default="configs/directional_short_perp_plan_gen.json")
    ap.add_argument("--plan-publish-alpha-cfg", default="configs/directional_short_perp_plan_gen.json")
    ap.add_argument("--max-positions", type=int, default=10)
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--pump-fade-gate-report", default="pump_fade_gate_report.json")
    ap.add_argument("--require-pump-fade-gate", action=argparse.BooleanOptionalAction, default=True)
    ap.add_argument("--min-pump-fade-tier", default="GO")
    ap.add_argument("--max-pump-fade-gate-age-sec", type=int, default=6 * 3600)
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "/var/lib/quant-sosofl/phase_e_current"
    out_root = Path(out_dir).resolve()

    t0 = _now_ms()
    steps: list[dict] = []

    ug_cfg = _resolve_path(str(args.universe_governance_cfg), out_root=out_root)
    screening_cfg = _resolve_path(str(args.screening_cfg), out_root=out_root)
    base_alpha_cfg = _resolve_path(str(args.base_alpha_cfg), out_root=out_root)
    plan_publish_alpha_cfg = _resolve_path(str(args.plan_publish_alpha_cfg), out_root=out_root)
    ug_candidates_csv = _resolve_path(str(args.universe_governance_candidates), out_root=out_root)

    if bool(args.require_pump_fade_gate):
        pf_gate_path = _resolve_path(str(args.pump_fade_gate_report), out_root=out_root)
        pf_rep = {}
        pf_ok = False
        pf_tier = ""
        pf_ts_ms = None
        try:
            pf_rep = json.loads(Path(pf_gate_path).read_text(encoding="utf-8"))
            pf_ok = bool(pf_rep.get("ok", False))
            pf_tier = str(pf_rep.get("tier", "") or "")
            pf_ts_ms = pf_rep.get("ts_ms", None)
        except Exception:
            pf_rep = {}
        min_tier = str(args.min_pump_fade_tier or "GO").strip().upper()
        need_rank = _tier_rank(min_tier)
        got_rank = _tier_rank(pf_tier)
        tier_ok = pf_ok and got_rank >= need_rank and got_rank >= 0
        age_ok = True
        if pf_ts_ms is not None:
            try:
                max_age_ms = int(max(0, int(args.max_pump_fade_gate_age_sec)) * 1000)
                if max_age_ms > 0:
                    age_ok = int(_now_ms() - int(pf_ts_ms)) <= max_age_ms
            except Exception:
                age_ok = False
        cand_present = True
        try:
            cand_present = bool((pf_rep.get("candidates") or {}).get("present", True))
        except Exception:
            cand_present = True
        eligible_n = None
        try:
            eligible_n = int(((pf_rep.get("candidates") or {}).get("eligible")) or 0)
        except Exception:
            eligible_n = None
        inputs_cand = ""
        try:
            inputs_cand = str((pf_rep.get("inputs") or {}).get("candidates_csv", "") or "")
        except Exception:
            inputs_cand = ""
        same_candidates = True
        if inputs_cand:
            same_candidates = _as_abs_posix(inputs_cand) == _as_abs_posix(ug_candidates_csv)
        gate_ok = tier_ok and age_ok and cand_present and same_candidates
        if not gate_ok:
            reasons = []
            if not pf_rep:
                reasons.append("missing_pump_fade_gate_report")
            if not tier_ok and pf_rep:
                reasons.append(f"pump_fade_gate_not_ok ok={bool(pf_ok)} tier={str(pf_tier)} need>={min_tier}")
            if not age_ok and pf_rep:
                reasons.append(f"pump_fade_gate_stale ts_ms={pf_ts_ms} max_age_sec={int(args.max_pump_fade_gate_age_sec)}")
            if not cand_present and pf_rep:
                reasons.append("pump_fade_candidates_missing_in_gate_report")
            if eligible_n is not None and eligible_n <= 0 and pf_rep:
                reasons.append(f"pump_fade_gate_eligible_le_0 eligible={eligible_n}")
            if not same_candidates and pf_rep:
                reasons.append("pump_fade_gate_candidates_csv_mismatch")
            rep = {
                "ts_ms": _now_ms(),
                "output_dir": out_root.as_posix(),
                "ok": False,
                "elapsed_ms": int(_now_ms() - t0),
                "failed_step": "pump_fade_gate",
                "failed_exit_code": 2,
                "reasons": reasons,
                "refs": {
                    "pump_fade_gate_report": _as_abs_posix(pf_gate_path),
                    "pump_fade_candidates_csv": _as_abs_posix(ug_candidates_csv),
                },
                "steps": steps,
            }
            _write_refresh_failure(out_root, rep)
            print(json.dumps(rep, ensure_ascii=False))
            return 2

    wl_arg = str(args.whitelist_csv or "").strip()
    if not wl_arg or wl_arg.upper() == "AUTO":
        wl_csv = _ensure_whitelist_from_candidates(out_root=out_root, candidates_csv=ug_candidates_csv, out_name="pump_fade_gate_eligible_whitelist.csv")
    else:
        wl_csv = _resolve_path(wl_arg, out_root=out_root)
    if bool(args.govern_universe):
        code = _run_module_main(
            "tools.universe_governance_report",
            [
                "tools/universe_governance_report.py",
                "--output-dir",
                str(out_root),
                "--cfg",
                ug_cfg,
                "--whitelist-csv",
                wl_csv,
                "--candidates-csv",
                ug_candidates_csv,
                "--write-report",
            ],
        )
        steps.append({"step": "universe_governance_report", "ts_ms": _now_ms(), "exit_code": int(code)})
        ug_report = {}
        try:
            ug_report = json.loads((out_root / "universe_governance_report.json").read_text(encoding="utf-8"))
        except Exception:
            ug_report = {}
        ug_ok = bool(ug_report.get("ok"))
        ug_selected = 0
        try:
            ug_selected = int((ug_report.get("output") or {}).get("selected") or 0)
        except Exception:
            ug_selected = 0
        if int(code) != 0 or (not ug_ok) or ug_selected <= 0:
            rep = {
                "ts_ms": _now_ms(),
                "output_dir": out_root.as_posix(),
                "ok": False,
                "elapsed_ms": int(_now_ms() - t0),
                "failed_step": "universe_governance_report",
                "failed_exit_code": int(code),
                "selected": ug_selected,
                "reasons": list(ug_report.get("reasons") or []),
                "refs": {"universe_governance_report": str((out_root / "universe_governance_report.json").as_posix())},
                "steps": steps,
            }
            _write_refresh_failure(out_root, rep)
            print(json.dumps(rep, ensure_ascii=False))
            return 2
        wl_csv = str((out_root / "universe_governance_whitelist.csv").as_posix())

    code = _run_module_main(
        "tools.strategy_screening_report",
        [
            "tools/strategy_screening_report.py",
            "--output-dir",
            str(out_root),
            "--cfg",
            screening_cfg,
            "--whitelist-csv",
            wl_csv,
        ],
    )
    steps.append({"step": "strategy_screening_report", "ts_ms": _now_ms(), "exit_code": int(code)})
    if int(code) != 0:
        rep = {
            "ts_ms": _now_ms(),
            "output_dir": out_root.as_posix(),
            "ok": False,
            "elapsed_ms": int(_now_ms() - t0),
            "failed_step": "strategy_screening_report",
            "failed_exit_code": int(code),
            "steps": steps,
        }
        _write_refresh_failure(out_root, rep)
        print(json.dumps(rep, ensure_ascii=False))
        return 2

    code = _run_module_main(
        "tools.lock_directional_short_perp_params",
        [
            "tools/lock_directional_short_perp_params.py",
            "--output-dir",
            str(out_root),
            "--base-cfg",
            base_alpha_cfg,
        ],
    )
    steps.append({"step": "lock_directional_short_perp_params", "ts_ms": _now_ms(), "exit_code": int(code)})
    if int(code) != 0:
        rep = {
            "ts_ms": _now_ms(),
            "output_dir": out_root.as_posix(),
            "ok": False,
            "elapsed_ms": int(_now_ms() - t0),
            "failed_step": "lock_directional_short_perp_params",
            "failed_exit_code": int(code),
            "steps": steps,
        }
        _write_refresh_failure(out_root, rep)
        print(json.dumps(rep, ensure_ascii=False))
        return 2

    argv = [
        "tools/phase_e_plan_publish.py",
        "--output-dir",
        str(out_root),
        "--strategy",
        "auto",
        "--alpha-cfg",
        plan_publish_alpha_cfg,
        "--alpha-cfg-latest-locked",
        "--whitelist-csv",
        wl_csv,
        "--max-positions",
        str(int(args.max_positions)),
    ]
    if bool(args.publish):
        argv.append("--publish")
    code = _run_module_main("tools.phase_e_plan_publish", argv)
    steps.append({"step": "phase_e_plan_publish", "ts_ms": _now_ms(), "publish": bool(args.publish), "exit_code": int(code)})
    if int(code) != 0:
        rep = {
            "ts_ms": _now_ms(),
            "output_dir": out_root.as_posix(),
            "ok": False,
            "elapsed_ms": int(_now_ms() - t0),
            "failed_step": "phase_e_plan_publish",
            "failed_exit_code": int(code),
            "steps": steps,
        }
        _write_refresh_failure(out_root, rep)
        print(json.dumps(rep, ensure_ascii=False))
        return 2

    rep = {
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "ok": True,
        "elapsed_ms": int(_now_ms() - t0),
        "steps": steps,
    }
    try:
        p = out_root / "strategy_refresh_report.json"
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        jl = out_root / "strategy_refresh_events.jsonl"
        with jl.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rep, ensure_ascii=False) + "\n")
    except Exception:
        pass

    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
