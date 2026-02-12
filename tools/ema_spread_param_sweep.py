"""
ema_spread_min_bps 参数扫描工具

目标：找到让两个坏窗口(30d_ago-0d 和 60d_ago-30d_ago)的 pos_ratio >= 0.5 的最优阈值
扫参范围：{0, 10, 20, 30, 40} bps
每个点跑：short_only + long_short、90d + 3×30d、base + stress、20币

盈利导向：找到能最大化通过门禁的最小阈值（避免过滤太严错过盈利机会）
"""
from __future__ import annotations

import argparse
import json
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

from tools.runtime_env import get_output_dir, resolve_cfg_path

@dataclass
class SweepResult:
    ema_spread_bps: float
    scenario: str
    window_pos_ratios: dict[str, float]
    always_negative_count: int
    gate_pass: bool
    reasons: list[str]


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _run_backtest_with_param(
    python_bin: str,
    ema_spread_bps: float,
    output_subdir: str,
    symbols_csv: str,
    max_symbols: int,
    stop_bps_sim: float,
    interval: str,
    min_hold_hours: int,
    days: int,
    modes: str,
    max_scenarios: int,
    include_stress: bool,
    segmented_90d: bool,
    binance_offline: bool,
) -> Dict[str, Any]:
    ema_mode = "off" if float(ema_spread_bps) <= 0 else "on"
    cmd = [
        python_bin,
        "-m",
        "tools.profitability_backtest_runner",
        "--symbols-csv",
        str(symbols_csv),
        "--max-symbols",
        str(int(max_symbols)),
        "--output-dir",
        str(output_subdir),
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
        "--ema-spread",
        str(ema_mode),
        "--ema-spread-min-bps",
        str(float(ema_spread_bps)),
    ]
    if int(max_scenarios) > 0:
        cmd.extend(["--max-scenarios", str(int(max_scenarios))])
    if segmented_90d:
        cmd.append("--segmented-90d")
    if not include_stress:
        cmd.append("--no-stress")
    if binance_offline:
        cmd.append("--binance-offline")
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=8 * 3600)
    parsed = {}
    try:
        parsed = json.loads(result.stdout) if result.stdout else {}
    except Exception:
        parsed = {}
    return {"returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr, "parsed": parsed}


def _run_matrix_gen(python_bin: str, report_json: str, output_dir: str) -> Dict[str, Any]:
    cmd = [
        python_bin,
        "-m",
        "tools.profitability_backtest_symbol_matrix",
        "--report-json",
        str(report_json),
        "--output-dir",
        str(output_dir),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    parsed = {}
    try:
        parsed = json.loads(result.stdout) if result.stdout else {}
    except Exception:
        parsed = {}
    return {"returncode": result.returncode, "stdout": result.stdout, "stderr": result.stderr, "parsed": parsed}


def _run_matrix_gate(python_bin: str, matrix_json: str, output_dir: str, acceptance_cfg: str) -> Dict[str, Any]:
    cmd = [
        python_bin,
        "-m",
        "tools.profitability_backtest_matrix_acceptance",
        "--matrix-json",
        str(matrix_json),
        "--output-dir",
        str(output_dir),
        "--acceptance",
        str(acceptance_cfg),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    try:
        parsed = json.loads(result.stdout) if result.stdout else {}
    except Exception:
        parsed = {}
    return {"returncode": result.returncode, "parsed": parsed, "stdout": result.stdout, "stderr": result.stderr}


def _extract_window_pos_ratios(gate_result: Dict[str, Any]) -> Dict[str, float]:
    """从门禁结果中提取各窗口的 pos_ratio"""
    ratios: dict[str, float] = {}
    parsed = gate_result.get("parsed", {})
    for sc in parsed.get("scenarios", []):
        if not isinstance(sc, dict):
            continue
        name = sc.get("scenario", "")
        for wp in sc.get("window_pos_ratio", []):
            if isinstance(wp, dict):
                w = wp.get("segment_window", "")
                pr = float(wp.get("pos_ratio", 0.0) or 0.0)
                key = f"{name}|{w}"
                ratios[key] = pr
    return ratios


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="EMA spread min bps parameter sweep")
    ap.add_argument("--python-bin", default="python", help="Python interpreter")
    ap.add_argument("--symbols-csv", default="configs/whitelists/universe_active.csv", help="Symbols CSV")
    ap.add_argument("--output-root", default="param_sweep", help="Output root dir (relative to OUTPUT_DIR if not absolute)")
    ap.add_argument("--matrix-acceptance", default="configs/profitability_backtest_matrix_acceptance.json")
    ap.add_argument("--sweep-values", default="0,10,20,30,40", help="Comma-separated bps values to sweep")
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
    ap.add_argument("--dry-run", action="store_true", help="Print commands without executing")
    args = ap.parse_args(argv)

    sweep_values = [float(v.strip()) for v in args.sweep_values.split(",") if v.strip()]
    results: List[Dict[str, Any]] = []
    timestamp = _utc_ms()
    symbols_csv = resolve_cfg_path(args.symbols_csv)
    output_root = Path(args.output_root)
    if not output_root.is_absolute():
        output_root = Path(get_output_dir()) / output_root
    
    print(f"{'='*60}")
    print(f"EMA Spread Min BPS Parameter Sweep")
    print(f"Sweep values: {sweep_values}")
    print(f"Symbols: {symbols_csv}")
    print(f"{'='*60}\n")

    for bps in sweep_values:
        print(f"\n{'='*60}")
        print(f"Testing ema_spread_min_bps = {bps}")
        print(f"{'='*60}")
        
        subdir = str(output_root / f"bps_{int(bps)}_{timestamp}")
        
        if args.dry_run:
            print(f"[DRY-RUN] Would run backtest with ema_spread_min_bps={bps}")
            print(f"[DRY-RUN] Output dir: {subdir}")
            continue
        
        # Step 1: Run backtest
        print(f"[1/3] Running backtest...")
        bt_result = _run_backtest_with_param(
            args.python_bin,
            bps,
            subdir,
            symbols_csv,
            max_symbols=int(args.max_symbols),
            stop_bps_sim=float(args.stop_bps_sim),
            interval=str(args.interval),
            min_hold_hours=int(args.min_hold_hours),
            days=int(args.days),
            modes=str(args.modes),
            max_scenarios=int(args.max_scenarios),
            include_stress=(not bool(args.no_stress)),
            segmented_90d=(not bool(args.no_segmented)),
            binance_offline=bool(args.binance_offline),
        )
        if bt_result["returncode"] != 0:
            print(f"[ERROR] Backtest failed: {bt_result['stderr'][:500]}")
            results.append({"ema_spread_bps": bps, "error": "backtest_failed"})
            continue
        report_json = str((bt_result.get("parsed") or {}).get("report_json") or "").strip()
        if not report_json:
            print(f"[ERROR] Backtest did not emit report_json")
            results.append({"ema_spread_bps": bps, "error": "missing_report_json"})
            continue
        
        # Step 2: Generate matrix
        print(f"[2/3] Generating symbol matrix...")
        matrix_result = _run_matrix_gen(args.python_bin, report_json=report_json, output_dir=subdir)
        if matrix_result["returncode"] != 0:
            print(f"[ERROR] Matrix gen failed: {matrix_result['stderr'][:500]}")
            results.append({"ema_spread_bps": bps, "error": "matrix_gen_failed"})
            continue
        matrix_json = str((matrix_result.get("parsed") or {}).get("out_json") or "").strip()
        if not matrix_json:
            print(f"[ERROR] Matrix gen did not emit out_json")
            results.append({"ema_spread_bps": bps, "error": "missing_matrix_json"})
            continue
        
        # Step 3: Run gate
        print(f"[3/3] Running matrix gate...")
        gate_result = _run_matrix_gate(args.python_bin, matrix_json=matrix_json, output_dir=subdir, acceptance_cfg=args.matrix_acceptance)
        parsed = gate_result.get("parsed", {})
        
        window_ratios = _extract_window_pos_ratios(gate_result)
        always_neg_count = 0
        for sc in parsed.get("scenarios", []):
            if isinstance(sc, dict):
                always_neg_count += len(sc.get("always_negative_symbols", []))
        
        result_entry = {
            "ema_spread_bps": bps,
            "gate_pass": bool(parsed.get("ok", False)),
            "reasons": parsed.get("reasons", []),
            "window_pos_ratios": window_ratios,
            "always_negative_symbols_total": always_neg_count,
            "output_dir": subdir,
            "report_json": report_json,
            "matrix_json": matrix_json,
        }
        results.append(result_entry)
        
        status = "✅ PASS" if result_entry["gate_pass"] else "❌ FAIL"
        print(f"\nResult for ema_spread_min_bps={bps}: {status}")
        if not result_entry["gate_pass"]:
            for r in result_entry["reasons"][:5]:
                print(f"  - {r}")
        if bool(args.stop_on_first_pass) and bool(result_entry["gate_pass"]):
            break
    
    # Summary
    print(f"\n{'='*60}")
    print("SWEEP SUMMARY")
    print(f"{'='*60}")
    print(f"{'BPS':<10} {'PASS':<8} {'ALWAYS_NEG':<12} {'FAIL_REASONS'}")
    print("-" * 60)
    
    first_pass_bps = None
    for r in results:
        if "error" in r:
            print(f"{r['ema_spread_bps']:<10} ERROR    {r.get('error','')}")
            continue
        status = "YES" if r["gate_pass"] else "NO"
        neg_count = r.get("always_negative_symbols_total", "?")
        reasons_short = "; ".join(r.get("reasons", [])[:2])[:40]
        print(f"{r['ema_spread_bps']:<10} {status:<8} {neg_count:<12} {reasons_short}")
        if r["gate_pass"] and first_pass_bps is None:
            first_pass_bps = r["ema_spread_bps"]
    
    if first_pass_bps is not None:
        print(f"\n🎯 RECOMMENDED: ema_spread_min_bps = {first_pass_bps}")
        print(f"   (First value that passes all gates)")
    else:
        print(f"\n⚠️ No parameter value passed all gates. Consider:")
        print(f"   1. Expanding sweep range (try 50, 60, 70)")
        print(f"   2. Adding volatility/chop filters (阶段2)")
        print(f"   3. Reviewing always_negative symbols for blacklist")
    
    # Write summary
    summary_path = Path(args.output_root) / f"sweep_summary_{timestamp}.json"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary = {
        "timestamp_ms": timestamp,
        "sweep_values": sweep_values,
        "symbols_csv": args.symbols_csv,
        "first_pass_bps": first_pass_bps,
        "results": results,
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
    }
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nSummary written to: {summary_path.as_posix()}")
    
    return 0 if first_pass_bps is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
