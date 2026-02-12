from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _output_dir(raw: str | None = None) -> Path:
    p = str(raw or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip()
    if p:
        return Path(p).resolve()
    return Path("/var/lib/quant-sosofl/phase_e_current")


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


def _write_json_atomic(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(path))


def _sha256_text(s: str) -> str:
    return hashlib.sha256((s or "").encode("utf-8", errors="ignore")).hexdigest()


def _as_bool_env(key: str, default: bool = False) -> bool:
    v = str(os.environ.get(key, "") or "").strip().lower()
    if not v:
        return bool(default)
    return v in {"1", "true", "yes", "y", "on"}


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


def _decision_bundle_promote_block(out_dir: Path) -> tuple[bool, dict]:
    p = out_dir / "decision_bundle.json"
    bundle = _read_json(p) if p.exists() else {}
    if not p.exists() or not isinstance(bundle, dict) or not bundle:
        return True, {"present": bool(p.exists()), "reason": "missing_or_empty_decision_bundle"}
    decision = str(bundle.get("decision", "") or "").strip().upper()
    action = str(bundle.get("action", "") or "").strip().upper()
    freeze = bool(bundle.get("freeze_change", False))
    blocked = bool(freeze or decision != "GO" or action != "CONTINUE")
    return blocked, {
        "present": True,
        "path": p.as_posix(),
        "decision": decision or None,
        "action": action or None,
        "freeze_change": freeze,
    }


def _load_state(out_dir: Path) -> dict:
    p = out_dir / "auto_promote_state.json"
    obj = _read_json(p) if p.exists() else {}
    return obj if isinstance(obj, dict) else {}


def _save_state(out_dir: Path, state: dict) -> None:
    _write_json_atomic(out_dir / "auto_promote_state.json", state if isinstance(state, dict) else {})


def _shadow_latest(out_dir: Path) -> tuple[dict, dict]:
    p = out_dir / "shadow_cc_latest.json"
    latest = _read_json(p) if p.exists() else {}
    meta = {"present": bool(p.exists()), "path": p.as_posix()}
    return latest if isinstance(latest, dict) else {}, meta


def _shadow_inputs(latest: dict) -> dict:
    inp = latest.get("challenger_inputs", {}) if isinstance(latest.get("challenger_inputs", {}), dict) else {}
    out = {}
    for k in ["whitelist_csv", "screening_cfg", "base_alpha_cfg", "plan_publish_alpha_cfg"]:
        v = str(inp.get(k, "") or "").strip()
        if v:
            out[k] = v
    try:
        mp = inp.get("max_positions", None)
        if mp is not None and int(mp) > 0:
            out["max_positions"] = int(mp)
    except Exception:
        pass
    return out


def _inputs_fingerprint(inp: dict) -> str:
    payload = json.dumps(inp if isinstance(inp, dict) else {}, ensure_ascii=False, sort_keys=True)
    return _sha256_text(payload)


def _apply_champion_override(out_dir: Path, *, source: str, shadow_dir: str | None, challenger_inputs: dict, fingerprint: str) -> Path:
    p = out_dir / "champion_strategy_override.json"
    rep = {
        "ts_ms": _now_ms(),
        "enabled": True,
        "source": str(source),
        "shadow_dir": (str(shadow_dir or "").strip() or None),
        "challenger_inputs": challenger_inputs if isinstance(challenger_inputs, dict) else {},
        "fingerprint": str(fingerprint),
    }
    rep.update(challenger_inputs if isinstance(challenger_inputs, dict) else {})
    _write_json_atomic(p, rep)
    return p


def _resolve_active_plan(out_dir: Path) -> Path | None:
    latest_txt = out_dir / "execution_plan_latest.txt"
    if latest_txt.exists():
        date = _read_text(latest_txt).strip()
        if date:
            p = out_dir / f"execution_plan_{date}.csv"
            if p.exists():
                return p
    latest_csv = out_dir / "execution_plan_latest.csv"
    if latest_csv.exists():
        return latest_csv
    cands = sorted(out_dir.glob("execution_plan_*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    return cands[0] if cands else None


def _safe_copy(src: Path, dst: Path) -> bool:
    try:
        if not src.exists():
            return False
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src.read_bytes())
        return True
    except Exception:
        return False


def run(*, output_dir: Path, cfg: dict) -> dict:
    out_dir = output_dir.resolve()
    t0 = _now_ms()

    if bool(cfg.get("rollback", False)):
        run_id = str(cfg.get("rollback_run_id", "") or "").strip()
        base = out_dir / "plan_gen" / "promotions"
        cands = []
        if base.exists():
            cands = sorted([p for p in base.glob("run_*") if p.is_dir()], key=lambda p: p.stat().st_mtime, reverse=True)
        chosen = None
        if run_id:
            p = base / run_id
            if p.exists() and p.is_dir():
                chosen = p
        if chosen is None:
            chosen = cands[0] if cands else None

        execute = bool(cfg.get("execute", False)) and _as_bool_env("PHASEE_ALLOW_AUTO_PROMOTE", False)
        restored = False
        restored_from = None
        if chosen is not None:
            prev = chosen / "prev_champion_strategy_override.json"
            if execute:
                if prev.exists():
                    _write_json_atomic(out_dir / "champion_strategy_override.json", _read_json(prev))
                else:
                    _write_json_atomic(out_dir / "champion_strategy_override.json", {"ts_ms": _now_ms(), "enabled": False, "source": "rollback"})
                restored = True
                restored_from = chosen.as_posix()
                if bool(cfg.get("refresh_now", False)):
                    _run_module_main("tools.phase_e_strategy_refresh", ["tools/phase_e_strategy_refresh.py", "--output-dir", str(out_dir), "--publish"])
        rep = {
            "schema": "phase_e_auto_promote_v1",
            "ts_ms": _now_ms(),
            "output_dir": out_dir.as_posix(),
            "ok": True,
            "status": "ROLLED_BACK" if restored else "ROLLBACK_DRYRUN",
            "elapsed_ms": int(_now_ms() - t0),
            "checks": {"promotion_dir": (chosen.as_posix() if isinstance(chosen, Path) else None)},
            "applied": {"enabled": bool(cfg.get("execute", False)), "allowed": bool(_as_bool_env("PHASEE_ALLOW_AUTO_PROMOTE", False)), "applied": bool(restored), "ref": restored_from},
            "refs": {"champion_strategy_override": (out_dir / "champion_strategy_override.json").as_posix()},
        }
        return rep

    required_consecutive = int(cfg.get("required_consecutive", 3) or 3)
    gate_cfg = str(cfg.get("shadow_cc_gate_cfg", "configs/shadow_cc_gate_policy.json") or "configs/shadow_cc_gate_policy.json")
    gate_max_age_sec = int(cfg.get("gate_max_age_sec", 6 * 3600) or 6 * 3600)
    refresh_now = bool(cfg.get("refresh_now", False))

    blocked, block_info = _decision_bundle_promote_block(out_dir)
    latest, latest_meta = _shadow_latest(out_dir)
    challenger_inputs = _shadow_inputs(latest)
    fp = _inputs_fingerprint(challenger_inputs) if challenger_inputs else ""

    state = _load_state(out_dir)
    prev_fp = str(state.get("fingerprint", "") or "")
    prev_ok = bool(state.get("prev_ok", False))
    prev_ts = int(state.get("prev_ts_ms", 0) or 0)
    prev_consec = int(state.get("consecutive_go", 0) or 0)

    gate_argv = ["tools/shadow_cc_gate.py", "--output-dir", str(out_dir), "--cfg", str(gate_cfg), "--write-report"]
    _run_module_main("tools.shadow_cc_gate", gate_argv)
    gate_rep = _read_json(out_dir / "shadow_cc_gate_report.json")
    tier = str(gate_rep.get("tier", "") or "").upper() if isinstance(gate_rep, dict) else ""
    gate_ok = gate_rep.get("ok", None) if isinstance(gate_rep, dict) else None
    gate_ts = int(gate_rep.get("ts_ms", 0) or 0) if isinstance(gate_rep, dict) else 0
    age_sec = int(max(0, (_now_ms() - gate_ts) // 1000)) if gate_ts > 0 else None
    fresh = (age_sec is not None) and (age_sec <= int(gate_max_age_sec))
    eligible_now = bool(gate_ok is True and tier == "GO" and fresh and (not blocked) and bool(fp))

    if eligible_now and prev_ok and prev_fp == fp and prev_ts > 0:
        consec = int(prev_consec) + 1
    elif eligible_now:
        consec = 1
    else:
        consec = 0

    state2 = {
        "ts_ms": _now_ms(),
        "prev_ok": bool(eligible_now),
        "prev_ts_ms": int(gate_ts) if gate_ts > 0 else None,
        "consecutive_go": int(consec),
        "fingerprint": fp or None,
    }
    _save_state(out_dir, state2)

    apply = bool(cfg.get("execute", False))
    allow = _as_bool_env("PHASEE_ALLOW_AUTO_PROMOTE", False)
    applied = False
    applied_ref = None
    refresh_exit_code = None
    promo_dir = None

    already = _read_json(out_dir / "champion_strategy_override.json")
    already_fp = str(already.get("fingerprint", "") or "") if isinstance(already, dict) else ""

    if apply and (not allow):
        apply = False

    if apply and eligible_now and consec >= int(required_consecutive) and fp and fp != already_fp:
        try:
            from tools.phase_e_control_plane import acquire_control_plane_lock, control_plane_enforced, control_plane_unlocked
        except Exception:
            acquire_control_plane_lock = None
            control_plane_enforced = lambda: False
            control_plane_unlocked = lambda: True
        if bool(control_plane_enforced()):
            if not bool(control_plane_unlocked()):
                blocked = True
            elif callable(acquire_control_plane_lock):
                ok_lock, _ = acquire_control_plane_lock()
                if not ok_lock:
                    blocked = True
        if not blocked:
            promo_dir = out_dir / "plan_gen" / "promotions" / f"run_{_now_ms()}"
            promo_dir.mkdir(parents=True, exist_ok=True)
            _safe_copy(out_dir / "shadow_cc_latest.json", promo_dir / "shadow_cc_latest.json")
            _safe_copy(out_dir / "shadow_cc_gate_report.json", promo_dir / "shadow_cc_gate_report.json")
            if (out_dir / "champion_strategy_override.json").exists():
                _safe_copy(out_dir / "champion_strategy_override.json", promo_dir / "prev_champion_strategy_override.json")
            act = _resolve_active_plan(out_dir)
            if act is not None:
                _safe_copy(act, promo_dir / f"prev_active_plan_{act.name}")
            if (out_dir / "execution_plan_latest.txt").exists():
                _safe_copy(out_dir / "execution_plan_latest.txt", promo_dir / "execution_plan_latest.txt")
            applied_ref = _apply_champion_override(
                out_dir,
                source="auto_promote",
                shadow_dir=(str(latest.get("shadow_dir", "") or "").strip() if isinstance(latest, dict) else None),
                challenger_inputs=challenger_inputs,
                fingerprint=str(fp),
            ).as_posix()
            applied = True
            if refresh_now:
                argv = ["tools/phase_e_strategy_refresh.py", "--output-dir", str(out_dir)]
                if challenger_inputs.get("whitelist_csv"):
                    argv += ["--whitelist-csv", str(challenger_inputs["whitelist_csv"])]
                if challenger_inputs.get("screening_cfg"):
                    argv += ["--screening-cfg", str(challenger_inputs["screening_cfg"])]
                if challenger_inputs.get("base_alpha_cfg"):
                    argv += ["--base-alpha-cfg", str(challenger_inputs["base_alpha_cfg"])]
                if challenger_inputs.get("plan_publish_alpha_cfg"):
                    argv += ["--plan-publish-alpha-cfg", str(challenger_inputs["plan_publish_alpha_cfg"])]
                if challenger_inputs.get("max_positions"):
                    argv += ["--max-positions", str(int(challenger_inputs["max_positions"]))]
                argv.append("--publish")
                refresh_exit_code = int(_run_module_main("tools.phase_e_strategy_refresh", argv))

    status = "READY" if (eligible_now and consec >= int(required_consecutive) and fp and fp != already_fp) else "HOLD"
    if blocked:
        status = "BLOCKED"

    rep = {
        "schema": "phase_e_auto_promote_v1",
        "ts_ms": _now_ms(),
        "output_dir": out_dir.as_posix(),
        "ok": True,
        "status": status,
        "elapsed_ms": int(_now_ms() - t0),
        "checks": {
            "decision_bundle": {"blocked": bool(blocked), **block_info},
            "shadow_cc_latest": latest_meta,
            "shadow_cc_gate": {
                "tier": tier or None,
                "ok": gate_ok,
                "ts_ms": (gate_ts if gate_ts > 0 else None),
                "age_sec": age_sec,
                "cap_age_sec": int(gate_max_age_sec),
            },
            "consecutive": {"go": int(consec), "need": int(required_consecutive)},
            "fingerprint": {"current": fp or None, "already": already_fp or None},
        },
        "inputs": {"challenger_inputs": challenger_inputs, "refresh_now": bool(refresh_now)},
        "applied": {"enabled": bool(cfg.get("execute", False)), "allowed": bool(allow), "applied": bool(applied), "ref": applied_ref, "refresh_exit_code": refresh_exit_code},
        "refs": {
            "shadow_cc_latest": (out_dir / "shadow_cc_latest.json").as_posix(),
            "shadow_cc_gate_report": (out_dir / "shadow_cc_gate_report.json").as_posix(),
            "promotion_dir": (promo_dir.as_posix() if isinstance(promo_dir, Path) else None),
            "champion_strategy_override": (out_dir / "champion_strategy_override.json").as_posix(),
            "active_plan": (_resolve_active_plan(out_dir).as_posix() if _resolve_active_plan(out_dir) is not None else None),
        },
    }
    return rep


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--required-consecutive", type=int, default=3)
    ap.add_argument("--shadow-cc-gate-cfg", default="configs/shadow_cc_gate_policy.json")
    ap.add_argument("--gate-max-age-sec", type=int, default=6 * 3600)
    ap.add_argument("--refresh-now", action="store_true")
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--rollback", action="store_true")
    ap.add_argument("--rollback-run-id", default="")
    args = ap.parse_args()

    out_dir = _output_dir(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    rep = run(
        output_dir=out_dir,
        cfg={
            "required_consecutive": int(args.required_consecutive),
            "shadow_cc_gate_cfg": str(args.shadow_cc_gate_cfg),
            "gate_max_age_sec": int(args.gate_max_age_sec),
            "refresh_now": bool(args.refresh_now),
            "execute": bool(args.execute),
            "rollback": bool(args.rollback),
            "rollback_run_id": str(args.rollback_run_id),
        },
    )
    _write_json_atomic(out_dir / "auto_promote_report.json", rep)
    try:
        p = out_dir / "auto_promote_events.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rep, ensure_ascii=False) + "\n")
    except Exception:
        pass
    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
