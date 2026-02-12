import argparse
import json
import os
import random
import time
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _output_root(output_dir: str) -> Path:
    v = str(output_dir or os.environ.get("OUTPUT_DIR", "reports")).strip() or "reports"
    v = os.path.expandvars(v)
    v = os.path.expanduser(v)
    return Path(v)


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _rotate_if_over(path: Path, max_bytes: int) -> str | None:
    try:
        if not path.exists():
            return None
        sz = int(path.stat().st_size)
        if sz < int(max_bytes):
            return None
    except Exception:
        return None
    ts = time.strftime("%Y%m%d%H%M%S", time.gmtime())
    rotated = path.with_name(f"{path.stem}.{ts}{path.suffix}")
    try:
        path.rename(rotated)
        path.write_text("", encoding="utf-8")
        return rotated.as_posix()
    except Exception:
        return None


def _rand_symbol(i: int) -> str:
    return f"SYM{i}USDT"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--duration-sec", type=int, default=2 * 3600)
    ap.add_argument("--tick-sec", type=float, default=5.0)
    ap.add_argument("--max-jsonl-mb", type=int, default=200)
    ap.add_argument("--symbols", type=int, default=20)
    ap.add_argument("--scenario", default="normal", choices=["normal", "time_skew", "net_fail", "api_fail", "mixed"])
    ap.add_argument("--emit-healthcheck", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    out_root = _output_root(args.output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    if int(args.seed or 0) != 0:
        random.seed(int(args.seed))

    t0 = time.time()
    end = t0 + int(args.duration_sec)
    max_bytes = int(args.max_jsonl_mb) * 1024 * 1024

    files = {
        "executor_events": out_root / "executor_events.jsonl",
        "alerts": out_root / "alerts.jsonl",
        "risk": out_root / "risk_events.jsonl",
        "recon": out_root / "reconciliation_report.jsonl",
        "snap": out_root / "live_pnl_snapshot.jsonl",
    }

    run_id = time.strftime("%Y%m%d_%H%M%S", time.gmtime()) + f"_{os.getpid()}"
    run_dir = out_root / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    _write_json(run_dir / "manifest.json", {"run_id": run_id, "ts_ms": _utc_ms(), "output_dir": run_dir.as_posix()})

    rotated: list[dict] = []
    ticks = 0
    last_mode = "NORMAL"

    # Simulation state
    sim_pnl = 0.0
    sim_funding = 0.0
    sim_fees = 0.0
    sim_pos_count = 0
    sim_notional = 0.0
    sim_skew_ms = 0.0
    injected = {"time_skew_spikes": 0, "net_fail_ticks": 0, "api_fail_ticks": 0, "halt_ticks": 0, "only_reduce_ticks": 0}
    warn_ms = 500
    only_reduce_ms = 900
    halt_ms = 1500
    scenario = str(args.scenario or "normal").strip().lower()
    inject_time = scenario in {"time_skew", "mixed"}
    inject_net = scenario in {"net_fail", "mixed"}
    inject_api = scenario in {"api_fail", "mixed"}

    while time.time() < end:
        now_ms = _utc_ms()
        ticks += 1

        sym_i = (ticks % max(1, int(args.symbols))) + 1
        symbol = _rand_symbol(sym_i)

        # Update simulation state
        if ticks % 5 == 0:
            sim_pnl += random.uniform(-5.0, 5.5)  # Slight positive drift
            sim_fees += random.uniform(0.1, 0.5)
            sim_funding += random.uniform(-0.1, 0.1)
        
        if ticks % 20 == 0:
            sim_pos_count = random.randint(0, 5)
            sim_notional = float(sim_pos_count) * random.uniform(100.0, 1000.0)

        if inject_time:
            if ticks % 50 == 0:
                sim_skew_ms = float(random.choice([1200, 1600]) * random.choice([-1, 1]))
                injected["time_skew_spikes"] += 1
            elif ticks % 50 in {1, 2, 3, 4, 5, 6, 7, 8, 9, 10}:
                sim_skew_ms = float(sim_skew_ms) * 0.93 + random.uniform(-15.0, 15.0)
            elif abs(float(sim_skew_ms)) > 250.0:
                sim_skew_ms = float(sim_skew_ms) * 0.95 + random.uniform(-25.0, 25.0)
            else:
                sim_skew_ms = float(sim_skew_ms) + random.uniform(-30.0, 30.0)
                sim_skew_ms = max(-250.0, min(250.0, float(sim_skew_ms)))
        else:
            sim_skew_ms = max(-50.0, min(50.0, float(sim_skew_ms) + random.uniform(-10.0, 10.0)))

        net_ok = True
        if inject_net and (ticks % 37) in {0, 1, 2}:
            net_ok = False
            injected["net_fail_ticks"] += 1

        api_ok = True
        if inject_api and (ticks % 29) in {0, 1}:
            api_ok = False
            injected["api_fail_ticks"] += 1

        desired_mode = "NORMAL"
        if abs(float(sim_skew_ms)) > float(halt_ms):
            desired_mode = "HALT"
        elif (abs(float(sim_skew_ms)) > float(only_reduce_ms)) or (not net_ok) or (not api_ok):
            desired_mode = "ONLY_REDUCE"
        elif abs(float(sim_skew_ms)) > float(warn_ms):
            desired_mode = "NORMAL"

        if desired_mode == "HALT":
            injected["halt_ticks"] += 1
        if desired_mode == "ONLY_REDUCE":
            injected["only_reduce_ticks"] += 1

        if desired_mode != last_mode:
            last_mode = desired_mode
            _append_jsonl(
                files["risk"],
                {"ts_ms": now_ms, "mode": "LIVE", "output_dir": run_dir.as_posix(), "new_mode": last_mode, "reason": "local_longrun"},
            )

        _append_jsonl(files["executor_events"], {"ts_ms": now_ms, "kind": "EXECUTOR_EVENT", "output_dir": run_dir.as_posix(), "symbol": symbol, "event": "tick"})
        if ticks % 5 == 0:
            _append_jsonl(
                files["executor_events"],
                {
                    "ts_ms": now_ms,
                    "mode": "LIVE",
                    "output_dir": run_dir.as_posix(),
                    "kind": "TIME_SKEW_SAMPLE",
                    "exchange_skew_ms": float(sim_skew_ms),
                    "exchange_skew_ms_public": float(sim_skew_ms),
                    "exchange_skew_ms_private": float(sim_skew_ms),
                    "exchange_skew_source": "simulated",
                    "time_local_ms": now_ms,
                    "time_server_ms": int(now_ms + int(sim_skew_ms)),
                    "time_skew_warn_ms": int(warn_ms),
                    "time_skew_only_reduce_ms": int(only_reduce_ms),
                    "time_skew_halt_ms": int(halt_ms),
                },
            )
        if (ticks % 7 == 0) or (abs(float(sim_skew_ms)) > float(warn_ms)):
            kind = "local_longrun"
            if abs(float(sim_skew_ms)) > float(warn_ms):
                kind = "time_skew_warn"
            _append_jsonl(
                files["alerts"],
                {"ts_ms": now_ms, "kind": kind, "note": None, "detail": {"tick": ticks, "skew_ms": float(sim_skew_ms), "net_ok": bool(net_ok), "api_ok": bool(api_ok)}},
            )
        if ticks % 13 == 0:
            _append_jsonl(files["recon"], {"ts_ms": now_ms, "mode": "NORMAL", "output_dir": run_dir.as_posix(), "severity": "OK", "counts": {"open_orders": 0, "positions": sim_pos_count}, "diffs": []})
        if ticks % 3 == 0:
            snap = {
                "ts_ms": now_ms,
                "mode": "NORMAL",
                "output_dir": run_dir.as_posix(),
                "account": {"positions_count": sim_pos_count, "total_notional": sim_notional, "total_unrealized_pnl": random.uniform(-50.0, 50.0)},
                "income_24h": {"net_income": sim_pnl, "funding": sim_funding, "fees": sim_fees},
                "income_since_start": {"net_income": sim_pnl},
                "today_income": {"net_income": sim_pnl},
            }
            _append_jsonl(files["snap"], snap)

        if bool(args.emit_healthcheck) and ticks % 5 == 0:
            pause_entries = bool(desired_mode in {"ONLY_REDUCE", "HALT"})
            connectivity = {
                "ok": bool(net_ok),
                "results": [
                    {"probe": "time", "ok": bool(net_ok), "sample": {"serverTime": int(now_ms + int(sim_skew_ms))}},
                    {"probe": "exchange_info", "ok": bool(net_ok), "sample": {"serverTime": int(now_ms + int(sim_skew_ms))}},
                ],
            }
            api_probe = {
                "ok": bool(api_ok),
                "time_offset_ms": float(sim_skew_ms),
                "open_orders_error": "" if api_ok else "SIMULATED_API_FAIL",
                "positions_error": "" if api_ok else "SIMULATED_API_FAIL",
            }
            health = {
                "ts_ms": now_ms,
                "mode": "LIVE",
                "output_dir": out_root.as_posix(),
                "pause_entries": pause_entries,
                "policy_hash": "local_longrun",
                "connectivity": connectivity,
                "time": {
                    "exchange_skew_ms": float(sim_skew_ms),
                    "exchange_skew_ms_public": float(sim_skew_ms),
                    "exchange_skew_ms_private": float(sim_skew_ms),
                    "exchange_skew_source": "simulated",
                },
                "api": {"open_orders_error": api_probe["open_orders_error"], "positions_error": api_probe["positions_error"], "probe": api_probe},
            }
            _write_json(out_root / "healthcheck.json", health)
            _write_json(out_root / "ops_state.json", {"ts_ms": now_ms, "pause_entries": pause_entries})

        for name, p in files.items():
            rp = _rotate_if_over(p, max_bytes=max_bytes)
            if rp:
                rotated.append({"ts_ms": now_ms, "file": name, "path": rp})

        time.sleep(max(0.0, float(args.tick_sec)) + random.uniform(0.0, 0.05))

    sizes = {}
    for name, p in files.items():
        try:
            sizes[name] = int(p.stat().st_size) if p.exists() else 0
        except Exception:
            sizes[name] = None

    report = {
        "ts_ms": _utc_ms(),
        "run_id": run_id,
        "output_dir": out_root.as_posix(),
        "duration_sec": int(args.duration_sec),
        "tick_sec": float(args.tick_sec),
        "ticks": ticks,
        "symbols": int(args.symbols),
        "max_jsonl_mb": int(args.max_jsonl_mb),
        "scenario": scenario,
        "injected": injected,
        "total_pnl": sim_pnl,
        "total_fees": sim_fees,
        "total_funding": sim_funding,
        "final_positions": sim_pos_count,
        "final_notional": sim_notional,
        "metrics": {
            "total_pnl": sim_pnl,
            "total_fees": sim_fees,
            "total_funding": sim_funding,
            "final_positions": sim_pos_count,
            "final_notional": sim_notional,
        },
        "sizes_bytes": sizes,
        "rotated": rotated,
    }
    _write_json(out_root / "local_longrun_report.json", report)
    print((out_root / "local_longrun_report.json").as_posix())


if __name__ == "__main__":
    main()
