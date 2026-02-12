import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _run(cmd: list[str], cwd: Path | None = None, timeout: int = 60) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=str(cwd) if cwd else None, timeout=timeout)
    out = ((p.stdout or "") + "\n" + (p.stderr or "")).strip()
    return int(p.returncode or 0), out


def _make_min_files(out: Path, *, max_total_notional: float = 100.0) -> None:
    pol = out / "risk_policy.json"
    _write_json(pol, {"limits": {"max_total_notional": float(max_total_notional)}})
    _write_json(out / "healthcheck.json", {"policy_path": str(pol)})
    _write_json(out / "daily_status.json", {"attribution": {"funding": 0.0, "fees": 0.0, "realized_pnl": 0.0, "net_income": 0.0}})
    _write_json(out / "cost_deviation_report.json", {"observed": {"fee_bps": 1.0, "adverse_slippage_bps_p90": 1.0}})
    _write_json(out / "exec_quality_redline_report.json", {"ok": True, "failed": []})
    _write_json(out / "cost_deviation_redline_report.json", {"ok": True, "failed": []})


def _scenario_short_squeeze(out: Path) -> None:
    _make_min_files(out, max_total_notional=100.0)
    now = _now_ms()
    _append_jsonl(out / "live_pnl_snapshot.jsonl", {"ts_ms": now, "account": {"total_notional": 100.0, "positions_count": 1, "total_unrealized_pnl": -2.0}})


def _scenario_funding_spike(out: Path) -> None:
    _make_min_files(out, max_total_notional=100.0)
    _write_json(out / "daily_status.json", {"attribution": {"funding": -1.0, "fees": 0.0, "realized_pnl": 0.0, "net_income": -1.0}})
    now = _now_ms()
    _append_jsonl(out / "live_pnl_snapshot.jsonl", {"ts_ms": now, "account": {"total_notional": 100.0, "positions_count": 1, "total_unrealized_pnl": 0.0}})


def _scenario_cost_spike(out: Path) -> None:
    _make_min_files(out, max_total_notional=100.0)
    _write_json(out / "cost_deviation_report.json", {"observed": {"fee_bps": 20.0, "adverse_slippage_bps_p90": 10.0}})
    now = _now_ms()
    _append_jsonl(out / "live_pnl_snapshot.jsonl", {"ts_ms": now, "account": {"total_notional": 100.0, "positions_count": 1, "total_unrealized_pnl": 0.0}})


def run_drill(base_output_dir: str) -> dict:
    base = Path(str(base_output_dir or "reports")).resolve()
    drill_root = base / "sandbox_drills"
    drill_root.mkdir(parents=True, exist_ok=True)
    exe = str(Path(sys.executable))

    scenarios = {
        "short_squeeze_drawdown": _scenario_short_squeeze,
        "funding_spike": _scenario_funding_spike,
        "cost_spike": _scenario_cost_spike,
    }
    results: dict[str, dict] = {}

    for name, fn in scenarios.items():
        out = drill_root / name
        if out.exists():
            for p in out.glob("*"):
                if p.is_file():
                    try:
                        p.unlink()
                    except Exception:
                        pass
        out.mkdir(parents=True, exist_ok=True)
        fn(out)
        rc, stdout = _run([exe, "-m", "tools.error_budget_report", "--output-dir", str(out), "--cfg", "configs/phase_e_error_budget_policy.json"], cwd=Path(__file__).resolve().parents[1], timeout=60)
        rep = {}
        try:
            rep = json.loads(stdout.splitlines()[-1])
        except Exception:
            rep = {"raw": stdout[-500:]}
        results[name] = {"rc": rc, "freeze_change": rep.get("freeze_change"), "freeze_reasons": rep.get("freeze_reasons"), "short_overlay": rep.get("short_overlay")}

    payload = {"ts_ms": _now_ms(), "ok": True, "output_dir": base.as_posix(), "drill_root": drill_root.as_posix(), "results": results}
    _write_json(base / "sandbox_drill_report.json", payload)
    return payload


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    args = ap.parse_args()
    output_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    payload = run_drill(output_dir)
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
