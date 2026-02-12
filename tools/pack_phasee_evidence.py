import argparse
import os
import json
import tarfile
import time
from pathlib import Path


def _add_if_exists(tar: tarfile.TarFile, src: Path, arcname: str) -> bool:
    if not src.exists():
        return False
    tar.add(str(src), arcname=arcname, recursive=True)
    return True


def _add_unique(tar: tarfile.TarFile, src: Path, arcname: str, added: set[str]) -> bool:
    key = str(arcname or "").strip()
    if not key or key in added:
        return False
    if _add_if_exists(tar, src, key):
        added.add(key)
        return True
    return False


def _latest_match(out_root: Path, pattern: str) -> Path | None:
    xs = sorted(out_root.glob(pattern), key=lambda p: p.stat().st_mtime if p.exists() else 0)
    return xs[-1] if xs else None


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


def _rel_under_output(out_root: Path, p: Path) -> str:
    try:
        rel = p.resolve().relative_to(out_root.resolve())
        return rel.as_posix()
    except Exception:
        return p.name


def pack(output_dir: str, run_id: str | None) -> dict:
    out_root = Path(str(output_dir)).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    runs_root = out_root / "acceptance_runs"
    snapshots_root = out_root / "snapshots"
    state_root: Path | None = None
    state_dir = str(os.environ.get("PHASEE_STATE_DIR", "") or "").strip()
    if state_dir:
        state_root = Path(state_dir).resolve()
    elif Path("/var/lib/quant-sosofl").exists():
        state_root = Path("/var/lib/quant-sosofl/phase_e_state")

    if run_id is None:
        if runs_root.exists():
            xs = sorted([p for p in runs_root.iterdir() if p.is_dir()], key=lambda p: p.name)
            run_id = xs[-1].name if xs else None
        else:
            run_id = None

    ts = int(time.time())
    pack_dir = out_root / "evidence_packs"
    pack_dir.mkdir(parents=True, exist_ok=True)
    pack_path = pack_dir / f"phasee_evidence_{ts}.tar.gz"

    included: list[str] = []
    with tarfile.open(str(pack_path), "w:gz") as tar:
        added: set[str] = set()
        decision_bundle = _read_json(out_root / "decision_bundle.json")
        refs = decision_bundle.get("refs", {}) if isinstance(decision_bundle.get("refs", {}), dict) else {}
        if _add_unique(tar, out_root / "decision_bundle.json", "decision_bundle.json", added):
            included.append("decision_bundle.json")
        if _add_unique(tar, out_root / "pipeline_report.json", "pipeline_report.json", added):
            included.append("pipeline_report.json")
        if isinstance(refs, dict) and refs:
            for k, v in refs.items():
                if not isinstance(v, str) or not v.strip():
                    continue
                p = Path(v).expanduser()
                if not p.is_absolute():
                    p = (out_root / p).resolve()
                if not p.exists():
                    continue
                arc = _rel_under_output(out_root, p)
                if _add_unique(tar, p, arc, added):
                    included.append(f"ref:{k}={arc}")

        if run_id:
            if _add_unique(tar, runs_root / run_id, f"acceptance_runs/{run_id}", added):
                included.append(f"acceptance_runs/{run_id}/")
        if _add_unique(tar, snapshots_root, "snapshots", added):
            included.append("snapshots/")

        for name in [
            "healthcheck.json",
            "oms_state.json",
            "ops_state.json",
            "status_snapshot_latest.json",
            "execute_plan_result.json",
            "m5_exec_quality_report.json",
            "plan_publish_report.json",
            "official_alignment_report.json",
            "binance_official_alignment_state.json",
            "auto_remediate_state.json",
            "telegram_notifier_state.json",
        ]:
            if _add_unique(tar, out_root / name, name, added):
                included.append(name)

        if state_root is not None:
            for name in ["auto_remediate_state.json", "telegram_notifier_state.json", "binance_official_alignment_state.json"]:
                if _add_unique(tar, state_root / name, f"state/{name}", added):
                    included.append(f"state/{name}")

        for name in [
            "alerts.jsonl",
            "executor_events.jsonl",
            "risk_events.jsonl",
            "reconciliation_report.jsonl",
        ]:
            if _add_unique(tar, out_root / name, name, added):
                included.append(name)

        plan_csv = _latest_match(out_root, "execution_plan_*.csv")
        if plan_csv is not None and _add_unique(tar, plan_csv, plan_csv.name, added):
            included.append(plan_csv.name)

    return {
        "ok": True,
        "ts": ts,
        "output_dir": str(out_root),
        "run_id": run_id,
        "pack_path": str(pack_path),
        "included": included,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", required=True)
    ap.add_argument("--run-id", default=None)
    args = ap.parse_args()
    report = pack(args.output_dir, args.run_id)
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
