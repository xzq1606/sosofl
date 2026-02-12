import argparse
import json
import time
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return obj if isinstance(obj, dict) else None


def _write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _read_plan_symbols(path: Path) -> list[str]:
    try:
        from tools.phase_gate import _load_plan_symbols  # type: ignore

        return _load_plan_symbols(path)
    except Exception:
        return []


def _pick_symbols(existing: list[str], extra: list[str], min_symbols: int) -> list[str]:
    base = [s for s in existing if str(s or "").strip()]
    want = max(int(min_symbols), 1)
    if len(base) >= want:
        return base[:]
    for s in extra:
        sym = "".join(ch for ch in str(s or "").upper() if ch.isalnum())
        if not sym:
            continue
        if sym in base:
            continue
        base.append(sym)
        if len(base) >= want:
            break
    return base


def run_rehearsal(
    output_dir: str,
    *,
    symbols: list[str] | None = None,
    min_symbols: int = 3,
    include_negative: bool = True,
) -> dict:
    root = Path(str(output_dir).replace("\\", "/").strip() or "reports")
    src_exec_path = root / "execute_plan_result.json"
    src_exec = _load_json(src_exec_path)
    src_health = _load_json(root / "healthcheck.json") or {}

    if not src_exec:
        rid = f"{time.strftime('%Y%m%d_%H%M%S')}_no_execute_plan_result"
        out = root / "rehearsals" / "m9_multi_symbol" / rid
        out.mkdir(parents=True, exist_ok=True)
        rep = {
            "ts_ms": _utc_ms(),
            "output_dir": root.as_posix(),
            "need_rehearsal": None,
            "min_symbols": int(min_symbols),
            "status": "FAIL",
            "ok": False,
            "msg": f"missing execute_plan_result.json in {root.as_posix()}",
            "warnings": [],
            "report_path": (out / "m9_multi_symbol_rehearsal_report.json").as_posix(),
        }
        _write_json(Path(rep["report_path"]), rep)
        return rep

    warnings: list[str] = []
    plan_path_s = str(src_exec.get("plan_path", "") or "").strip()
    if plan_path_s:
        plan_path = Path(plan_path_s)
        if not plan_path.exists():
            plan_path = root / Path(plan_path_s).name
    else:
        plan_path = None
        warnings.append("plan_path_missing_in_execute_plan_result")
    plan_syms = _read_plan_symbols(plan_path) if plan_path else []
    if plan_path and not plan_syms:
        warnings.append("plan_syms_empty_from_plan_path")

    run_id = str(src_exec.get("run_id", "") or "").strip()
    plan_hash = str(src_exec.get("plan_hash", "") or "").strip()
    ts_ms = int(src_exec.get("ts_ms", 0) or 0)
    if ts_ms <= 0:
        ts_ms = _utc_ms()
        warnings.append("ts_ms_missing_in_execute_plan_result")
    effective_run_id = run_id or f"rehearsal_{ts_ms}"
    if not run_id:
        warnings.append("run_id_missing_in_execute_plan_result")
    if not plan_hash:
        warnings.append("plan_hash_missing_in_execute_plan_result")

    extra_syms = symbols if symbols is not None else ["BTCUSDT", "ETHUSDT", "XRPUSDT", "BNBUSDT", "SOLUSDT"]
    final_syms = _pick_symbols(plan_syms, extra_syms, int(min_symbols))

    need = len(plan_syms) < int(min_symbols)
    base = {
        "ts_ms": _utc_ms(),
        "output_dir": root.as_posix(),
        "need_rehearsal": bool(need),
        "min_symbols": int(min_symbols),
        "plan_symbols_count": int(len(plan_syms)),
        "final_symbols": final_syms,
        "warnings": warnings,
        "source": {
            "run_id": run_id,
            "effective_run_id": effective_run_id,
            "plan_hash": plan_hash,
            "ts_ms": ts_ms,
            "plan_path": str(plan_path.as_posix()) if plan_path else "",
        },
    }
    if not need:
        return {**base, "status": "SKIP", "ok": None, "report_path": ""}

    rid = f"{time.strftime('%Y%m%d_%H%M%S')}_{run_id or 'no_run_id'}"
    out = root / "rehearsals" / "m9_multi_symbol" / rid
    out.mkdir(parents=True, exist_ok=True)

    plan_csv = out / "execution_plan_rehearsal.csv"
    lines = ["Symbol,Capital,Leverage,Weight"]
    w = 1.0 / float(len(final_syms)) if final_syms else 1.0
    for s in final_syms:
        lines.append(f"{s},100,1,{w}")
    plan_csv.write_text("\n".join(lines) + "\n", encoding="utf-8")

    _write_json(out / "healthcheck.json", src_health or {"ts_ms": ts_ms, "pause_entries": False, "policy_hash": "unknown", "time": {"exchange_skew_ms": 0}})
    _write_json(
        out / "execute_plan_result.json",
        {
            "ts_ms": ts_ms,
            "run_id": effective_run_id,
            "mode": str(src_exec.get("mode", "LIVE") or "LIVE"),
            "dry_run": False,
            "testnet": bool(src_exec.get("testnet", True)),
            "plan_path": plan_csv.as_posix(),
            "plan_hash": plan_hash,
            "results": [],
        },
    )

    ev_path = out / "executor_events.jsonl"

    for sym in final_syms:
        _append_jsonl(
            ev_path,
            {
                "ts_ms": ts_ms - 1_000,
                "run_id": effective_run_id,
                "plan_hash": plan_hash,
                "mode": str(src_exec.get("mode", "LIVE") or "LIVE"),
                "kind": "STOP_PRESENT",
                "symbol": sym,
                "rehearsal": True,
            },
        )

    from tools.phase_gate import _check_m9  # type: ignore

    ok, msg = _check_m9(out)
    neg = None
    if include_negative:
        out_bad = out / "negative_wrong_run_id"
        out_bad.mkdir(parents=True, exist_ok=True)
        (out_bad / "execution_plan_rehearsal.csv").write_text(plan_csv.read_text(encoding="utf-8"), encoding="utf-8")
        _write_json(out_bad / "healthcheck.json", _load_json(out / "healthcheck.json") or {})
        _write_json(out_bad / "execute_plan_result.json", _load_json(out / "execute_plan_result.json") or {})
        for sym in final_syms:
            _append_jsonl(
                out_bad / "executor_events.jsonl",
                {
                    "ts_ms": ts_ms - 1_000,
                    "run_id": "WRONG",
                    "plan_hash": plan_hash,
                    "mode": str(src_exec.get("mode", "LIVE") or "LIVE"),
                    "kind": "STOP_PRESENT",
                    "symbol": sym,
                    "rehearsal": True,
                },
            )
        ok_bad, msg_bad = _check_m9(out_bad)
        neg = {"wrong_run_id_ok": bool(ok_bad), "wrong_run_id_msg": str(msg_bad)}

    rep = {**base, "status": "DONE", "ok": bool(ok), "msg": str(msg), "report_path": (out / "m9_multi_symbol_rehearsal_report.json").as_posix()}
    if neg is not None:
        rep["negative"] = neg
    _write_json(Path(rep["report_path"]), rep)
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--symbols", default="")
    ap.add_argument("--min-symbols", type=int, default=3)
    ap.add_argument("--no-negative", action="store_true")
    args = ap.parse_args()
    if args.output_dir:
        out = str(args.output_dir).strip()
    else:
        try:
            from tools.runtime_env import get_output_dir

            out = get_output_dir()
        except Exception:
            out = "reports"
    out = out.replace("\\", "/").strip() or "reports"
    syms = [s.strip() for s in str(args.symbols or "").split(",") if s.strip()]
    rep = run_rehearsal(out, symbols=syms or None, min_symbols=int(args.min_symbols), include_negative=(not bool(args.no_negative)))
    print(json.dumps(rep, ensure_ascii=False))


if __name__ == "__main__":
    main()
