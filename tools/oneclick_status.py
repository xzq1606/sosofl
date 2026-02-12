from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def _read_json(path: Path) -> dict | None:
    if not path.exists() or not path.is_file():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _to_int(x) -> int | None:
    if x is None:
        return None
    try:
        return int(x)
    except Exception:
        return None


def _p(path: Path) -> str:
    try:
        return str(path.resolve()).replace("\\", "/")
    except Exception:
        return str(path).replace("\\", "/")

def _now_ms() -> int:
    return int(time.time() * 1000)


def _unlock_countdown(cap: dict, *, now_ms: int) -> dict | None:
    if not isinstance(cap, dict) or not cap:
        return None
    risk = cap.get("risk", {}) if isinstance(cap.get("risk", {}), dict) else {}
    inputs = cap.get("inputs", {}) if isinstance(cap.get("inputs", {}), dict) else {}
    if not isinstance(risk, dict) or not isinstance(inputs, dict):
        return None
    window_hours = float(inputs.get("window_hours", 24.0) or 24.0)
    cap_n = int(inputs.get("internal_only_reduce_events_cap", 0) or 0)
    internal_n = int(risk.get("internal_only_reduce_events", risk.get("only_reduce_events", 0)) or 0)
    internal_last = int(risk.get("internal_only_reduce_last_ts_ms", 0) or 0)
    if cap_n <= 0 or internal_last <= 0:
        return None
    need_drop = max(0, internal_n - cap_n)
    unlock_at = internal_last + int(window_hours * 3600 * 1000)
    return {
        "present": True,
        "window_hours": float(window_hours),
        "internal": int(internal_n),
        "cap": int(cap_n),
        "need_drop": int(need_drop),
        "internal_last_ts_ms": int(internal_last),
        "unlock_at_ts_ms": int(unlock_at),
        "unlock_in_sec": max(0, int((unlock_at - now_ms) / 1000)),
    }

def _pick_production_gate(output_dir: Path, *, current_run_id: str) -> dict:
    def pack(path: Path, rep: dict | None, run_id: str | None) -> dict:
        ts_ms = _to_int(rep.get("ts_ms", None)) if isinstance(rep, dict) else None
        ok = (bool(rep.get("ok", False)) if isinstance(rep, dict) else None) if rep is not None else None
        age_sec = None
        if ts_ms is not None and ts_ms > 0:
            age_sec = float(max(0, int(_now_ms() - int(ts_ms)))) / 1000.0
        return {
            "path": _p(path),
            "ts_ms": ts_ms,
            "ok": ok,
            "run_id": run_id,
            "age_sec": age_sec,
        }

    if str(current_run_id or "").strip():
        p = output_dir / "acceptance_runs" / str(current_run_id).strip() / "production_gate_report.json"
        rep = _read_json(p)
        ts = _to_int(rep.get("ts_ms", None)) if isinstance(rep, dict) else None
        if isinstance(rep, dict) and rep and ts is not None and ts > 0:
            return pack(p, rep, str(current_run_id).strip())

    base = output_dir / "acceptance_runs"
    best = None
    best_ts = None
    if base.exists() and base.is_dir():
        runs = sorted([p for p in base.iterdir() if p.is_dir()], key=lambda x: x.name, reverse=True)
        for d in runs[:80]:
            rp = d / "production_gate_report.json"
            rep = _read_json(rp)
            if not isinstance(rep, dict) or not rep:
                continue
            ts = _to_int(rep.get("ts_ms", None))
            if ts is None or ts <= 0:
                continue
            if best_ts is None or ts >= best_ts:
                best_ts = ts
                best = pack(rp, rep, d.name)
    if isinstance(best, dict):
        return best
    if str(current_run_id or "").strip():
        p = output_dir / "acceptance_runs" / str(current_run_id).strip() / "production_gate_report.json"
        rep = _read_json(p)
        if rep is not None:
            return pack(p, rep, str(current_run_id).strip())
    return {"path": "", "ts_ms": None, "ok": None, "run_id": None, "age_sec": None}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oneclick_status")
    ap.add_argument("--output-dir", default="", help="覆盖 OUTPUT_DIR（默认读取环境变量）")
    ap.add_argument("--format", choices=["text", "json"], default="text")
    args = ap.parse_args(argv)

    out = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip() or "reports"
    output_dir = Path(out)
    now_ms = _now_ms()

    health_path = output_dir / "healthcheck.json"
    conclude_path = output_dir / "daily_reports" / "phase_e_auto_conclude_latest.json"
    st_path = output_dir / "acceptance_state.json"
    cap_path = output_dir / "capital_readiness_report.json"

    health = _read_json(health_path) or {}
    conclude = _read_json(conclude_path) or {}
    st = _read_json(st_path) or {}
    cap = _read_json(cap_path) or {}
    cap_unlock = _unlock_countdown(cap, now_ms=now_ms)

    mode = str(health.get("mode", "") or "").strip() or "UNKNOWN"
    pause_entries = bool(health.get("pause_entries", False))
    ops_pause_reason = health.get("ops_pause_reason", None)
    if ops_pause_reason is not None:
        ops_pause_reason = str(ops_pause_reason)

    conclude_status = str(conclude.get("status", "") or conclude.get("action", "") or "UNKNOWN").strip() or "UNKNOWN"
    conclude_ts = _to_int(conclude.get("ts_ms", None))

    run_id = str(st.get("current_run_id", "") or "").strip()
    gate = _pick_production_gate(output_dir, current_run_id=run_id)
    gate_ok = gate.get("ok", None)

    payload = {
        "schema": "oneclick_status_v1",
        "status": {
            "mode": mode,
            "pause_entries": pause_entries,
            "ops_pause_reason": ops_pause_reason,
            "conclude_status": conclude_status,
            "gate_ok": gate_ok,
            "run_id": run_id or None,
            "gate_run_id": gate.get("run_id", None),
        },
        "evidence": {
            "healthcheck": {"path": _p(health_path), "ts_ms": _to_int(health.get("ts_ms", None))},
            "conclude": {"path": _p(conclude_path), "ts_ms": conclude_ts},
            "production_gate": gate,
            "capital_readiness": {
                "path": _p(cap_path),
                "ts_ms": _to_int(cap.get("ts_ms", None)) if isinstance(cap, dict) else None,
                "decision": (str(cap.get("decision", "") or "").strip() or None) if isinstance(cap, dict) else None,
                "unlock_countdown": cap_unlock,
            },
        },
    }

    if args.format == "json":
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(
        f"mode={mode} pause_entries={str(pause_entries).lower()} ops_pause_reason={ops_pause_reason} "
        f"conclude={conclude_status} gate_ok={gate_ok} run_id={run_id or ''}"
    )
    ev = payload["evidence"]
    print(
        f"EVIDENCE health={ev['healthcheck']['path']} ts_ms={ev['healthcheck']['ts_ms']} "
        f"conclude={ev['conclude']['path']} ts_ms={ev['conclude']['ts_ms']} "
        f"gate_report={ev['production_gate']['path']} ts_ms={ev['production_gate']['ts_ms']}"
    )
    cap_ev = ev.get("capital_readiness", {}) if isinstance(ev.get("capital_readiness", {}), dict) else {}
    cd = cap_ev.get("unlock_countdown", None)
    if isinstance(cd, dict) and cd.get("unlock_in_sec", None) is not None:
        s = int(cd.get("unlock_in_sec", 0) or 0)
        mins = round(s / 60.0, 1)
        print(
            f"CAPITAL_READINESS decision={cap_ev.get('decision', None)} unlock_in_min={mins} "
            f"(internal={cd.get('internal')}/{cd.get('cap')} need_drop={cd.get('need_drop')})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
