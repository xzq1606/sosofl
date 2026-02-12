import argparse
import json
import time
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _read_recent_jsonl(path: Path, *, min_ts_ms: int, max_bytes: int = 32_000_000) -> list[dict]:
    if not path.exists():
        return []
    size = int(path.stat().st_size)
    start = max(0, size - int(max_bytes))
    out: list[dict] = []
    with path.open("rb") as f:
        f.seek(start)
        if start > 0:
            f.readline()
        for raw in f:
            try:
                line = raw.decode("utf-8", errors="ignore").strip()
            except Exception:
                continue
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            ts = int(obj.get("ts_ms") or 0)
            if ts and ts >= int(min_ts_ms):
                out.append(obj)
    out.sort(key=lambda x: int(x.get("ts_ms") or 0))
    return out


def run(output_dir: str, *, window_min: int = 120, min_positions: int = 2) -> dict:
    root = Path(str(output_dir).replace("\\", "/").strip() or "reports")
    now_ms = _utc_ms()
    min_ts_ms = now_ms - int(window_min) * 60_000
    src = root / "live_pnl_snapshot.jsonl"
    rows = _read_recent_jsonl(src, min_ts_ms=min_ts_ms)

    evidence: list[dict] = []
    max_positions = 0
    for r in rows:
        acct = r.get("account") if isinstance(r.get("account"), dict) else {}
        pc = int(acct.get("positions_count") or 0)
        if pc > max_positions:
            max_positions = pc
        if pc >= int(min_positions):
            evidence.append(
                {
                    "ts_ms": int(r.get("ts_ms") or 0),
                    "positions_count": pc,
                    "total_notional": acct.get("total_notional", None),
                    "total_unrealized_pnl": acct.get("total_unrealized_pnl", None),
                }
            )

    rep = {
        "ts_ms": now_ms,
        "output_dir": root.as_posix(),
        "source": src.as_posix(),
        "window_min": int(window_min),
        "min_positions": int(min_positions),
        "samples": int(len(rows)),
        "max_positions_count": int(max_positions),
        "has_multi_symbol_evidence": bool(evidence),
        "evidence": evidence[-200:],
    }

    out_dir = root / "evidence" / "multi_symbol_positions"
    out_path = out_dir / f"multi_symbol_positions_{time.strftime('%Y%m%d_%H%M%S')}.json"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rep["report_path"] = out_path.as_posix()
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--window-min", type=int, default=120)
    ap.add_argument("--min-positions", type=int, default=2)
    args = ap.parse_args()
    if args.output_dir:
        out = str(args.output_dir).strip()
    else:
        try:
            from tools.runtime_env import get_output_dir

            out = get_output_dir()
        except Exception:
            out = "reports"
    rep = run(out, window_min=int(args.window_min), min_positions=int(args.min_positions))
    print(json.dumps(rep, ensure_ascii=False))


if __name__ == "__main__":
    main()

