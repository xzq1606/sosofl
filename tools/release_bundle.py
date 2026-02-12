import argparse
import hashlib
import json
import os
import re
import time
from pathlib import Path

from tools.package_repo import build_zip, build_zip_allowlist
from tools.repo_fingerprint import compute_content_hash


def _sha256_hex_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _sanitize_release_name(name: str) -> str:
    s = str(name or "").strip()
    if not s:
        return ""
    s = re.sub(r"[^a-zA-Z0-9._-]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("._-")
    return s


def _default_key_files() -> list[str]:
    return [
        "tools/phase_gate.py",
        "tools/production_gate.py",
        "src/strategies/trend_short.py",
        "src/strategies/trend_short_enhanced.py",
        "src/core/backtest_engine.py",
        "src/core/models.py",
        "src/core/data_feed.py",
        "run_universe_rank.py",
        "tools/trendshort_backtest.py",
        "tools/trendshort_enhanced_backtest.py",
        "tools/trendshort_attribution_report.py",
        "tools/trendshort_experiment_summary.py",
        "tools/trendshort_bundle_to_rankcsv.py",
        "tools/universe_filter_from_csv.py",
        "tools/trendshort_90d_acceptance.py",
        "tools/trendshort_enhanced_param_sweep.py",
        "configs/trendshort_rollout_100_acceptance.json",
        "configs/daily_pipeline_mainnet_rollout_100.json",
        "configs/risk_policies/risk_policy_rollout_100.json",
        "configs/profiles/rollout_100.json",
        "configs/strategy_allocations/mainnet_rollout_100.json",
    ]


def _default_key_files_runtime_phasee() -> list[str]:
    return [
        "run_executor_loop.py",
        "run_executor.py",
        "tools/production_gate.py",
        "tools/ops_pause.py",
        "tools/execute_plan.py",
        "tools/phase_e_pipeline_controller.py",
        "tools/phase_e_strategy_refresh.py",
        "tools/phase_e_auto_conclude.py",
        "tools/phase_e_auto_upgrade.py",
        "configs/phase_e_pipeline_policy.json",
        "configs/phase_e_auto_conclude_policy.json",
        "configs/strategy_screening_policy_phase_e.json",
        "configs/universe_governance_policy.json",
        "deploy/systemd/quant-sosofl-phasee-executor-loop.service",
        "deploy/systemd/quant-sosofl-phasee-pipeline-controller.service",
        "deploy/systemd/quant-sosofl-phasee-strategy-refresh.service",
        "deploy/systemd/quant-sosofl-phasee-auto-conclude.service",
        "deploy/systemd/quant-sosofl-phasee-auto-upgrade.service",
        "deploy/systemd/quant-sosofl-phasee-production-gate.service",
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-dir", default="")
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--release-name", default="")
    ap.add_argument("--mode", default="full")
    ap.add_argument("--key-file", action="append", default=[])
    ap.add_argument("--exclude", action="append", default=[])
    args = ap.parse_args(argv)

    repo_dir = Path(str(args.repo_dir).strip()) if str(args.repo_dir).strip() else _repo_root()
    repo_dir = repo_dir.resolve()

    release_name = _sanitize_release_name(str(args.release_name))
    if not release_name:
        release_name = f"release_{time.strftime('%Y%m%d_%H%M%S')}"

    base_out_dir = Path(str(args.out_dir).strip()).resolve() if str(args.out_dir).strip() else (repo_dir / "release_artifacts")
    out_dir = (base_out_dir / release_name).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    mode = str(args.mode or "full").strip().lower()
    content_hash, file_count = compute_content_hash(repo_dir)
    build_info = {"ts_ms": int(time.time() * 1000), "content_hash": content_hash, "file_count": int(file_count)}
    (out_dir / "build_info.json").write_text(json.dumps(build_info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    default_key_files = _default_key_files_runtime_phasee() if mode in {"runtime_phasee", "phasee_runtime", "runtime"} else _default_key_files()
    key_files = [p.strip().replace("\\", "/") for p in (list(args.key_file or []) or default_key_files) if str(p or "").strip()]
    key_files = sorted(set(key_files))

    missing: list[str] = []
    key_file_hashes: list[dict] = []
    for rel in key_files:
        p = (repo_dir / rel).resolve()
        if not p.exists() or not p.is_file():
            missing.append(rel)
            continue
        sha = _sha256_hex_file(p)
        key_file_hashes.append({"path": rel, "sha256": sha, "bytes": int(p.stat().st_size)})

    if missing:
        payload = {"error": "missing_key_files", "missing": missing, "out_dir": out_dir.as_posix()}
        (out_dir / "release_error.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(payload, ensure_ascii=False))
        return 2

    exclude = list(args.exclude or [])
    if not exclude:
        exclude = [
            ".git*",
            ".venv*",
            ".mcp*",
            ".site*",
            ".tmp*",
            "secrets*",
            "reports*",
            "reports_mainnet*",
            "release_artifacts*",
            "release_artifacts/**",
            "logs*",
            "temp_debug*",
            "temp_debug/**",
            "**/__pycache__/*",
            "**/__pycache__/**",
        ]
        if mode in {"runtime_phasee", "phasee_runtime", "runtime"}:
            exclude.extend(
                [
                    "docs*",
                    "docs/**",
                    "tests*",
                    "tests/**",
                    "scripts*",
                    "scripts/**",
                    "data*",
                    "data/**",
                    "*.png",
                    "*.jpg",
                    "*.jpeg",
                    "*.pdf",
                    "*.zip",
                    "*.tgz",
                ]
            )
    try:
        rel_out_dir = out_dir.relative_to(repo_dir).as_posix()
        if rel_out_dir and rel_out_dir not in {".", "./"}:
            exclude.append(rel_out_dir)
            exclude.append(f"{rel_out_dir}/**")
    except Exception:
        pass

    zip_path = out_dir / f"quant-sosofl_{release_name}.zip"
    if mode in {"runtime_phasee", "phasee_runtime", "runtime"}:
        include = [
            "src/**",
            "tools/**",
            "configs/**",
            "deploy/systemd/**",
            "run_executor_loop.py",
            "run_executor.py",
            "run_execution_plan.py",
            "run_daily_pipeline.py",
            "run_daily_instructions.py",
            "requirements.txt",
        ]
        rep = build_zip_allowlist(repo_dir=repo_dir, out_path=zip_path, include=include, exclude=exclude)
    else:
        rep = build_zip(repo_dir=repo_dir, out_path=zip_path, exclude=exclude)
    zip_sha256 = _sha256_hex_file(zip_path)

    sha_lines: list[str] = []
    sha_lines.append(f"{zip_sha256}  {zip_path.name}")
    if mode not in {"runtime_phasee", "phasee_runtime", "runtime"}:
        sha_lines.append(f"{content_hash}  REPO_CONTENT_HASH")
    for it in key_file_hashes:
        sha_lines.append(f"{it['sha256']}  {it['path']}")
    (out_dir / "sha256sum.txt").write_text("\n".join(sha_lines) + "\n", encoding="utf-8")

    meta = {
        "ts_ms": int(time.time() * 1000),
        "release_name": release_name,
        "repo_dir": repo_dir.as_posix(),
        "out_dir": out_dir.as_posix(),
        "package": {"path": rep["path"], "sha256": zip_sha256, "files": rep["files"], "bytes": rep["bytes"]},
        "build_info": build_info,
        "key_files": key_file_hashes,
    }
    (out_dir / "release_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(meta, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
