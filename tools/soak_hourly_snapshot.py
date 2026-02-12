import argparse
import json
import os
import time
from pathlib import Path


def _load_json(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_text(path: Path, s: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(s.strip() + "\n", encoding="utf-8")


def _fmt_ms(ts_ms: int | None) -> str:
    if not ts_ms:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(int(ts_ms) / 1000))
    except Exception:
        return str(ts_ms)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", default="configs/m6_acceptance_24h.json")
    ap.add_argument("--output-dir", default="")
    args = ap.parse_args()

    try:
        from tools.runtime_env import get_output_dir
    except Exception:
        get_output_dir = None

    out_dir = str(args.output_dir or "").strip() or (get_output_dir() if get_output_dir else str(os.environ.get("OUTPUT_DIR", "reports")))
    out_root = Path(out_dir)

    cfg_path = str(args.cfg or "configs/m6_acceptance_24h.json").strip()
    cfg = _load_json(Path(cfg_path)) or {}

    from tools.acceptance_run_registry import append_event, get_current_run_id
    from tools.soak_summary import generate_soak_summary

    run_id = get_current_run_id()
    summary = generate_soak_summary(out_root, cfg, cfg_path)

    ts_ms = int(summary.get("ts_ms", 0) or int(time.time() * 1000))
    run_dir = out_root / "acceptance_runs" / run_id
    hourly_dir = run_dir / "hourly"
    stem = time.strftime("%Y%m%d_%H%M%S", time.localtime(ts_ms / 1000))
    json_path = hourly_dir / f"soak_summary_{stem}.json"
    txt_path = hourly_dir / f"soak_summary_{stem}.txt"
    latest_json = hourly_dir / "soak_summary_latest.json"
    latest_txt = hourly_dir / "soak_summary_latest.txt"

    payload = dict(summary)
    payload["run_id"] = run_id
    payload["paths"] = {
        "json": str(json_path),
        "txt": str(txt_path),
        "latest_json": str(latest_json),
        "latest_txt": str(latest_txt),
    }

    _write_json(json_path, payload)
    _write_json(latest_json, payload)

    status = str(payload.get("status", "") or "").upper() or "UNKNOWN"
    reasons = payload.get("reasons", []) if isinstance(payload.get("reasons", []), list) else []
    start_ms = int(payload.get("start_ms", 0) or 0)
    end_ms = int(payload.get("end_ms", 0) or 0)
    last_recon = (payload.get("recon", {}) or {}).get("last_severity", None)
    only_reduce_n = int(((payload.get("risk", {}) or {}).get("only_reduce_events", 0) or 0))
    halt_n = int(((payload.get("risk", {}) or {}).get("halt_events", 0) or 0))
    skew = ((payload.get("time", {}) or {}).get("exchange_skew", {}) or {}).get("abs_skew_ms", {}) or {}
    skew_p95 = skew.get("p95", None)
    skew_max = skew.get("max", None)

    lines = [
        f"ts={_fmt_ms(ts_ms)}",
        f"run_id={run_id}",
        f"window={_fmt_ms(start_ms)} .. {_fmt_ms(end_ms)}",
        f"status={status}",
        f"recon_last={last_recon}",
        f"risk_only_reduce_events={only_reduce_n} halt_events={halt_n}",
        f"time_abs_skew_ms_p95={skew_p95} max={skew_max}",
        f"reasons={reasons}",
        f"json={json_path}",
    ]
    txt = "\n".join(lines)
    _write_text(txt_path, txt)
    _write_text(latest_txt, txt)

    append_event(
        "soak_hourly_snapshot",
        status=status,
        cfg_path=cfg_path,
        summary_path=str(json_path),
        summary_latest_path=str(latest_json),
        reasons=reasons,
    )
    print(txt)


if __name__ == "__main__":
    main()

