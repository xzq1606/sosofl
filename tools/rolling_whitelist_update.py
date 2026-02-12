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


def _run(cmd: list[str], timeout_s: int) -> dict[str, Any]:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    return {"returncode": int(p.returncode), "stdout": p.stdout, "stderr": p.stderr, "parsed": _json_loads_maybe(p.stdout)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--python-bin", default="python")
    ap.add_argument("--symbols-csv", default="configs/whitelists/universe_active.csv")
    ap.add_argument("--output-dir", default="", help="Base output dir (defaults to OUTPUT_DIR)")
    ap.add_argument("--fast-slows", default="24/72")
    ap.add_argument("--modes", default="short_only")
    ap.add_argument("--days", type=int, default=90)
    ap.add_argument("--interval", default="1h")
    ap.add_argument("--min-hold-hours", type=int, default=4)
    ap.add_argument("--stop-bps-sim", type=float, default=350.0)
    ap.add_argument("--max-symbols", type=int, default=20)
    ap.add_argument("--max-scenarios", type=int, default=1)
    ap.add_argument("--no-stress", action="store_true")
    ap.add_argument("--no-segmented", action="store_true")
    ap.add_argument("--binance-offline", action="store_true")

    ap.add_argument("--signal-confirm-bars", type=int, default=4)
    ap.add_argument("--ema-spread-min-bps", type=float, default=20.0)

    ap.add_argument("--windows", default="[30d_ago,0d_ago]")
    ap.add_argument("--kinds", default="baseline,stress")
    ap.add_argument("--deny-symbols", default="BCH/USDT,LTC/USDT")
    ap.add_argument("--min-symbols", type=int, default=5)

    ap.add_argument("--active-whitelist-csv", default="configs/whitelists/universe_active.csv")
    args = ap.parse_args(argv)

    ts = _utc_ms()
    symbols_csv = resolve_cfg_path(args.symbols_csv)
    base_out = Path(str(args.output_dir or "")).expanduser()
    if not str(base_out).strip():
        base_out = Path(get_output_dir())
    if not base_out.is_absolute():
        base_out = Path(get_output_dir()) / base_out
    out_root = base_out / "whitelist_updates" / f"run_{ts}"
    out_root.mkdir(parents=True, exist_ok=True)

    runner_cmd = [
        str(args.python_bin),
        "-m",
        "tools.profitability_backtest_runner",
        "--symbols-csv",
        str(symbols_csv),
        "--max-symbols",
        str(int(args.max_symbols)),
        "--output-dir",
        str(out_root),
        "--stop-bps-sim",
        str(float(args.stop_bps_sim)),
        "--interval",
        str(args.interval),
        "--min-hold-hours",
        str(int(args.min_hold_hours)),
        "--days",
        str(int(args.days)),
        "--modes",
        str(args.modes),
        "--fast-slows",
        str(args.fast_slows),
        "--max-scenarios",
        str(int(args.max_scenarios)),
        "--signal-confirm",
        "on",
        "--signal-confirm-bars",
        str(int(args.signal_confirm_bars)),
        "--ema-spread",
        "on",
        "--ema-spread-min-bps",
        str(float(args.ema_spread_min_bps)),
    ]
    if bool(args.no_stress):
        runner_cmd.append("--no-stress")
    if not bool(args.no_segmented):
        runner_cmd.append("--segmented-90d")
    if bool(args.binance_offline):
        runner_cmd.append("--binance-offline")

    runner_res = _run(runner_cmd, timeout_s=12 * 3600)
    report_json = str((runner_res.get("parsed") or {}).get("report_json") or "").strip()
    if runner_res["returncode"] != 0 or not report_json:
        manifest = {"ok": False, "stage": "runner", "runner": runner_res}
        (out_root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(manifest, ensure_ascii=False))
        return 1

    matrix_cmd = [
        str(args.python_bin),
        "-m",
        "tools.profitability_backtest_symbol_matrix",
        "--report-json",
        str(report_json),
        "--output-dir",
        str(out_root),
    ]
    matrix_res = _run(matrix_cmd, timeout_s=1200)
    matrix_csv = str((matrix_res.get("parsed") or {}).get("out_csv") or "").strip()
    if matrix_res["returncode"] != 0 or not matrix_csv:
        manifest = {"ok": False, "stage": "matrix", "runner": runner_res, "matrix": matrix_res}
        (out_root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(manifest, ensure_ascii=False))
        return 1

    active_csv = Path(str(args.active_whitelist_csv))
    if not active_csv.is_absolute():
        active_csv = Path(__file__).resolve().parents[1] / active_csv
    active_csv = active_csv.resolve()
    active_csv.parent.mkdir(parents=True, exist_ok=True)

    wl_cmd = [
        str(args.python_bin),
        "-m",
        "tools.symbols_whitelist_from_profitability_matrix_csv",
        "--matrix-csv",
        str(matrix_csv),
        "--output-dir",
        str(out_root),
        "--windows",
        str(args.windows),
        "--kinds",
        str(args.kinds),
        "--deny-symbols",
        str(args.deny_symbols),
        "--min-symbols",
        str(int(args.min_symbols)),
        "--out-csv",
        str(active_csv),
    ]
    wl_res = _run(wl_cmd, timeout_s=600)
    ok = wl_res["returncode"] == 0

    manifest = {
        "ok": ok,
        "output_dir": str(out_root).replace("\\", "/"),
        "active_whitelist_csv": str(active_csv).replace("\\", "/"),
        "runner": {"cmd": runner_cmd, "returncode": runner_res["returncode"], "parsed": runner_res.get("parsed", {})},
        "matrix": {"cmd": matrix_cmd, "returncode": matrix_res["returncode"], "parsed": matrix_res.get("parsed", {})},
        "whitelist": {"cmd": wl_cmd, "returncode": wl_res["returncode"], "parsed": wl_res.get("parsed", {})},
    }
    (out_root / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
