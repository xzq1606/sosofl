from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from typing import Any

from tools.runtime_env import get_output_dir, resolve_cfg_path

def _utc_ms() -> int:
    return int(time.time() * 1000)


def _json_loads_maybe(s: str) -> dict:
    try:
        obj = json.loads(s or "")
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _run_runner(
    python_bin: str,
    output_dir: str,
    symbols_csv: str,
    max_symbols: int,
    max_scenarios: int,
    stop_bps_sim: float,
    interval: str,
    min_hold_hours: int,
    days: int,
    modes: str,
    include_stress: bool,
    segmented_90d: bool,
    binance_offline: bool,
    ema_spread_min_bps: float,
    signal_confirm_bars: int,
    chop_window_bars: int,
    chop_ratio_max: float,
) -> dict[str, Any]:
    cmd = [
        python_bin,
        "-m",
        "tools.profitability_backtest_runner",
        "--symbols-csv",
        str(symbols_csv),
        "--max-symbols",
        str(int(max_symbols)),
        "--output-dir",
        str(output_dir),
        "--stop-bps-sim",
        str(float(stop_bps_sim)),
        "--interval",
        str(interval),
        "--min-hold-hours",
        str(int(min_hold_hours)),
        "--days",
        str(int(days)),
        "--modes",
        str(modes),
        "--max-scenarios",
        str(int(max_scenarios)),
        "--ema-spread",
        "on" if float(ema_spread_min_bps) > 0 else "off",
        "--ema-spread-min-bps",
        str(float(ema_spread_min_bps)),
        "--signal-confirm",
        "on" if int(signal_confirm_bars) > 1 else "off",
        "--signal-confirm-bars",
        str(int(signal_confirm_bars)),
        "--chop-filter",
        "on" if float(chop_ratio_max) < 1.0 else "off",
        "--chop-window-bars",
        str(int(chop_window_bars)),
        "--chop-ratio-max",
        str(float(chop_ratio_max)),
    ]
    if not include_stress:
        cmd.append("--no-stress")
    if segmented_90d:
        cmd.append("--segmented-90d")
    if binance_offline:
        cmd.append("--binance-offline")
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=12 * 3600)
    parsed = _json_loads_maybe(p.stdout)
    return {"returncode": int(p.returncode), "parsed": parsed, "stdout": p.stdout, "stderr": p.stderr}


def _run_matrix(python_bin: str, report_json: str, output_dir: str) -> dict[str, Any]:
    cmd = [
        python_bin,
        "-m",
        "tools.profitability_backtest_symbol_matrix",
        "--report-json",
        str(report_json),
        "--output-dir",
        str(output_dir),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=1200)
    parsed = _json_loads_maybe(p.stdout)
    return {"returncode": int(p.returncode), "parsed": parsed, "stdout": p.stdout, "stderr": p.stderr}


def _run_gate(python_bin: str, matrix_json: str, acceptance: str) -> dict[str, Any]:
    cmd = [
        python_bin,
        "-m",
        "tools.profitability_backtest_matrix_acceptance",
        "--matrix-json",
        str(matrix_json),
        "--acceptance",
        str(acceptance),
        "--output-dir",
        str(Path(matrix_json).resolve().parents[2]),
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    parsed = _json_loads_maybe(p.stdout)
    return {"returncode": int(p.returncode), "parsed": parsed, "stdout": p.stdout, "stderr": p.stderr}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--python-bin", default="python")
    ap.add_argument("--symbols-csv", default="configs/whitelists/universe_active.csv")
    ap.add_argument("--output-root", default="param_sweep/chop_filter")
    ap.add_argument("--matrix-acceptance", default="configs/profitability_backtest_matrix_acceptance.json")
    ap.add_argument("--chop-ratio-max", default="1.0,0.8,0.6,0.5,0.4,0.3,0.25,0.2")
    ap.add_argument("--chop-window-bars", type=int, default=48)
    ap.add_argument("--ema-spread-min-bps", type=float, default=20.0)
    ap.add_argument("--signal-confirm-bars", type=int, default=4)
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--modes", default="short_only")
    ap.add_argument("--max-symbols", type=int, default=20)
    ap.add_argument("--max-scenarios", type=int, default=1)
    ap.add_argument("--stop-bps-sim", type=float, default=350.0)
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--min-hold-hours", type=int, default=4)
    ap.add_argument("--no-stress", action="store_true")
    ap.add_argument("--no-segmented", action="store_true")
    ap.add_argument("--binance-offline", action="store_true")
    ap.add_argument("--stop-on-first-pass", action="store_true")
    args = ap.parse_args(argv)

    ratio_list: list[float] = []
    for x in str(args.chop_ratio_max or "").split(","):
        x = x.strip()
        if not x:
            continue
        try:
            ratio_list.append(float(x))
        except Exception:
            continue
    ratio_list = ratio_list or [1.0, 0.8, 0.6, 0.5, 0.4, 0.3, 0.25, 0.2]

    ts = _utc_ms()
    symbols_csv = resolve_cfg_path(args.symbols_csv)
    out_root = Path(str(args.output_root))
    if not out_root.is_absolute():
        out_root = Path(get_output_dir()) / out_root
    out_root = out_root / f"run_{ts}"
    out_root.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    first_pass = None
    for ratio in ratio_list:
        tag = f"cr{int(round(float(ratio) * 100))}"
        out_dir = out_root / tag
        out_dir.mkdir(parents=True, exist_ok=True)

        runner_res = _run_runner(
            python_bin=str(args.python_bin),
            output_dir=str(out_dir),
            symbols_csv=str(symbols_csv),
            max_symbols=int(args.max_symbols),
            max_scenarios=int(args.max_scenarios),
            stop_bps_sim=float(args.stop_bps_sim),
            interval=str(args.interval),
            min_hold_hours=int(args.min_hold_hours),
            days=int(args.days),
            modes=str(args.modes),
            include_stress=(not bool(args.no_stress)),
            segmented_90d=(not bool(args.no_segmented)),
            binance_offline=bool(args.binance_offline),
            ema_spread_min_bps=float(args.ema_spread_min_bps),
            signal_confirm_bars=int(args.signal_confirm_bars),
            chop_window_bars=int(args.chop_window_bars),
            chop_ratio_max=float(ratio),
        )
        report_json = str((runner_res.get("parsed") or {}).get("report_json") or "").strip()
        if int(runner_res["returncode"]) != 0 or not report_json:
            results.append({"chop_ratio_max": float(ratio), "error": "runner_failed", "output_dir": str(out_dir).replace("\\", "/")})
            continue

        matrix_res = _run_matrix(str(args.python_bin), report_json=report_json, output_dir=str(out_dir))
        matrix_json = str((matrix_res.get("parsed") or {}).get("out_json") or "").strip()
        if int(matrix_res["returncode"]) != 0 or not matrix_json:
            results.append({"chop_ratio_max": float(ratio), "error": "matrix_failed", "output_dir": str(out_dir).replace("\\", "/")})
            continue

        gate_res = _run_gate(str(args.python_bin), matrix_json=matrix_json, acceptance=str(args.matrix_acceptance))
        parsed = gate_res.get("parsed") or {}
        ok = bool(parsed.get("ok", False))
        results.append(
            {
                "chop_ratio_max": float(ratio),
                "chop_window_bars": int(args.chop_window_bars),
                "ema_spread_min_bps": float(args.ema_spread_min_bps),
                "signal_confirm_bars": int(args.signal_confirm_bars),
                "gate_pass": ok,
                "reasons": parsed.get("reasons", []),
                "output_dir": str(out_dir).replace("\\", "/"),
                "report_json": str(report_json).replace("\\", "/"),
                "matrix_json": str(matrix_json).replace("\\", "/"),
            }
        )
        if ok and first_pass is None:
            first_pass = float(ratio)
            if bool(args.stop_on_first_pass):
                break

    summary = {
        "timestamp_ms": ts,
        "symbols_csv": str(symbols_csv),
        "chop_ratio_max_list": ratio_list,
        "chop_window_bars": int(args.chop_window_bars),
        "ema_spread_min_bps": float(args.ema_spread_min_bps),
        "signal_confirm_bars": int(args.signal_confirm_bars),
        "first_pass_chop_ratio_max": first_pass,
        "matrix_acceptance": str(args.matrix_acceptance),
        "runner": {
            "days": int(args.days),
            "modes": str(args.modes),
            "max_symbols": int(args.max_symbols),
            "max_scenarios": int(args.max_scenarios),
            "stop_bps_sim": float(args.stop_bps_sim),
            "interval": str(args.interval),
            "min_hold_hours": int(args.min_hold_hours),
            "include_stress": (not bool(args.no_stress)),
            "segmented_90d": (not bool(args.no_segmented)),
            "binance_offline": bool(args.binance_offline),
        },
        "results": results,
    }
    summary_path = out_root / "sweep_summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if first_pass is not None else 2


if __name__ == "__main__":
    raise SystemExit(main())
