import argparse
import gzip
import os
import time
from pathlib import Path


def _is_yes(s: str | None) -> bool:
    return str(s or "").strip().upper() in {"1", "TRUE", "YES", "Y"}


def _rotate_one(path: Path, suffix: str, compress: bool) -> dict:
    if not path.exists() or not path.is_file():
        return {"path": str(path), "rotated": False, "reason": "missing"}
    ts = time.strftime("%Y%m%d_%H%M%S", time.gmtime(time.time()))
    rotated = path.with_name(f"{path.name}.{ts}.{suffix}")
    path.rename(rotated)
    out = {"path": str(path), "rotated": True, "rotated_path": str(rotated)}
    if compress:
        gz_path = Path(str(rotated) + ".gz")
        with rotated.open("rb") as f_in, gzip.open(gz_path, "wb") as f_out:
            f_out.writelines(f_in)
        rotated.unlink(missing_ok=True)
        out["compressed_path"] = str(gz_path)
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--output-dir", default=os.environ.get("OUTPUT_DIR", "reports"))
    p.add_argument("--compress", action="store_true")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--min-size-mb", type=float, default=100.0)
    args = p.parse_args(argv)

    if not (args.yes or _is_yes(os.environ.get("CONFIRM_ROTATE"))):
        raise SystemExit("Refusing to rotate without --yes or CONFIRM_ROTATE=1")

    out_dir = Path(str(args.output_dir)).resolve()
    targets = [
        out_dir / "executor_events.jsonl",
        out_dir / "mcp_audit.jsonl",
        out_dir / "risk_events.jsonl",
        out_dir / "reconciliation_report.jsonl",
        out_dir / "alerts.jsonl",
    ]

    results = []
    for f in targets:
        if not f.exists():
            results.append({"path": str(f), "rotated": False, "reason": "missing"})
            continue
        size_mb = f.stat().st_size / (1024 * 1024)
        if size_mb < float(args.min_size_mb):
            results.append({"path": str(f), "rotated": False, "reason": f"size_mb<{args.min_size_mb}", "size_mb": size_mb})
            continue
        results.append(_rotate_one(f, suffix="rot", compress=bool(args.compress)))

    for r in results:
        print(r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

