import argparse
import json
import os
import shutil
import time
from pathlib import Path

from tools import emergency_rotate_events
from tools import pack_phasee_evidence


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(_read_text(path))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _ts_label() -> str:
    return time.strftime("%Y%m%d_%H%M%S", time.localtime(time.time()))


def _latest_run_id(output_root: Path) -> str | None:
    runs_root = output_root / "acceptance_runs"
    if not runs_root.exists():
        return None
    xs = sorted([p for p in runs_root.iterdir() if p.is_dir()], key=lambda p: p.name)
    return xs[-1].name if xs else None


def _rotate_targets(output_root: Path, min_size_mb: float, compress: bool) -> list[dict]:
    targets = [
        output_root / "executor_events.jsonl",
        output_root / "mcp_audit.jsonl",
        output_root / "risk_events.jsonl",
        output_root / "reconciliation_report.jsonl",
        output_root / "alerts.jsonl",
    ]
    results: list[dict] = []
    for f in targets:
        if not f.exists():
            results.append({"path": str(f), "rotated": False, "reason": "missing"})
            continue
        try:
            size_mb = f.stat().st_size / (1024 * 1024)
        except Exception:
            results.append({"path": str(f), "rotated": False, "reason": "stat_failed"})
            continue
        if size_mb < float(min_size_mb):
            results.append({"path": str(f), "rotated": False, "reason": f"size_mb<{min_size_mb}", "size_mb": size_mb})
            continue
        try:
            results.append(emergency_rotate_events._rotate_one(f, suffix="rot", compress=compress))
        except Exception as e:
            results.append({"path": str(f), "rotated": False, "reason": "rotate_failed", "error": str(e)})
    return results


def archive_output_dir(
    output_dir: str,
    archive_root: str | None,
    label: str,
    rotate: bool,
    rotate_min_size_mb: float,
    rotate_compress: bool,
    mode: str,
    apply: bool,
) -> dict:
    out_root = Path(str(output_dir)).resolve()
    db = _read_json(out_root / "decision_bundle.json")
    stage = str(db.get("stage", "") or "").strip() or None
    run_id = _latest_run_id(out_root)
    ts = _ts_label()

    if archive_root is None or not str(archive_root).strip():
        archive_root_p = out_root.parent / "archives"
    else:
        archive_root_p = Path(str(archive_root)).expanduser().resolve()
    archive_root_p.mkdir(parents=True, exist_ok=True)

    archive_dir = archive_root_p / f"phase_e_{label}_{ts}"
    new_output_dir = out_root

    plan = {
        "schema": "phase_e_archive_output_dir_v1",
        "ts": ts,
        "output_dir": str(out_root),
        "mode": mode,
        "label": label,
        "stage": stage,
        "run_id": run_id,
        "archive_dir": str(archive_dir),
        "apply": bool(apply),
        "actions": [],
    }

    rotate_results = None
    if rotate:
        plan["actions"].append(
            {"kind": "rotate_events", "min_size_mb": float(rotate_min_size_mb), "compress": bool(rotate_compress)}
        )
    plan["actions"].append({"kind": "pack_phasee_evidence", "run_id": run_id})
    if mode == "archive":
        plan["actions"].append({"kind": "move_output_dir", "to": str(archive_dir)})
        plan["actions"].append({"kind": "create_new_output_dir", "path": str(out_root)})

    if not apply:
        return plan

    out_root.mkdir(parents=True, exist_ok=True)

    if rotate:
        rotate_results = _rotate_targets(out_root, rotate_min_size_mb, rotate_compress)

    pack_report = pack_phasee_evidence.pack(str(out_root), run_id)

    moved = None
    if mode == "archive":
        if archive_dir.exists():
            raise RuntimeError(f"archive_dir_exists:{archive_dir}")
        out_mode = None
        try:
            out_mode = out_root.stat().st_mode & 0o777
        except Exception:
            out_mode = None

        shutil.move(str(out_root), str(archive_dir))
        moved = {"from": str(out_root), "to": str(archive_dir)}
        new_output_dir = out_root
        new_output_dir.mkdir(parents=True, exist_ok=True)
        if out_mode is not None:
            try:
                os.chmod(str(new_output_dir), out_mode)
            except Exception:
                pass

    meta = {
        "schema": "phase_e_archive_meta_v1",
        "ts": ts,
        "label": label,
        "stage": stage,
        "run_id": run_id,
        "original_output_dir": str(out_root),
        "archive_dir": str(archive_dir),
        "new_output_dir": str(new_output_dir),
        "rotate_results": rotate_results,
        "pack_report": pack_report,
        "moved": moved,
    }
    meta_path = (archive_dir if mode == "archive" else out_root) / "archive_meta.json"
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    meta["ok"] = True
    return meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="phase_e_archive_output_dir")
    ap.add_argument("--output-dir", default=os.environ.get("OUTPUT_DIR", "reports"))
    ap.add_argument("--archive-root", default=os.environ.get("PHASEE_ARCHIVE_ROOT", ""))
    ap.add_argument("--label", default=os.environ.get("PHASEE_ARCHIVE_LABEL", "testnet"))
    ap.add_argument("--mode", choices=["snapshot", "archive"], default="archive")
    ap.add_argument("--rotate-events", action="store_true")
    ap.add_argument("--rotate-min-size-mb", type=float, default=100.0)
    ap.add_argument("--rotate-compress", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--format", choices=["json", "text"], default="json")
    args = ap.parse_args(argv)

    report = archive_output_dir(
        output_dir=str(args.output_dir),
        archive_root=str(args.archive_root or "").strip() or None,
        label=str(args.label or "").strip() or "testnet",
        rotate=bool(args.rotate_events),
        rotate_min_size_mb=float(args.rotate_min_size_mb),
        rotate_compress=bool(args.rotate_compress),
        mode=str(args.mode),
        apply=bool(args.apply),
    )

    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    status = "DRY_RUN" if not bool(args.apply) else "APPLIED"
    print(f"{status} mode={args.mode} output_dir={report.get('output_dir')} archive_dir={report.get('archive_dir')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
