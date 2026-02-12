import argparse
import fnmatch
import os
import time
import zipfile
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _should_exclude(rel_posix: str, patterns: list[str]) -> bool:
    top = (rel_posix.split("/", 1)[0] if rel_posix else "").strip()
    if top in {".git", ".venv", "secrets", "reports", "release_artifacts", "__pycache__"}:
        return True
    for pat in patterns:
        if fnmatch.fnmatch(rel_posix, pat):
            return True
    parts = rel_posix.split("/")
    for i in range(1, len(parts) + 1):
        sub = "/".join(parts[:i])
        for pat in patterns:
            if fnmatch.fnmatch(sub, pat):
                return True
    return False


def build_zip(repo_dir: Path, out_path: Path, exclude: list[str]) -> dict:
    repo_dir = repo_dir.resolve()
    out_path_resolved = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in repo_dir.rglob("*"):
            if not p.is_file():
                continue
            try:
                if p.resolve() == out_path_resolved:
                    continue
            except Exception:
                pass
            rel = p.relative_to(repo_dir).as_posix()
            if _should_exclude(rel, exclude):
                continue
            zf.write(p, arcname=rel)
            n += 1
    return {"files": n, "bytes": int(out_path.stat().st_size), "path": out_path.as_posix()}


def _should_include(rel_posix: str, patterns: list[str]) -> bool:
    if not patterns:
        return True
    for pat in patterns:
        if fnmatch.fnmatch(rel_posix, pat):
            return True
    parts = rel_posix.split("/")
    for i in range(1, len(parts) + 1):
        sub = "/".join(parts[:i])
        for pat in patterns:
            if fnmatch.fnmatch(sub, pat):
                return True
    return False


def build_zip_allowlist(repo_dir: Path, out_path: Path, include: list[str], exclude: list[str]) -> dict:
    repo_dir = repo_dir.resolve()
    out_path_resolved = out_path.resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in repo_dir.rglob("*"):
            if not p.is_file():
                continue
            try:
                if p.resolve() == out_path_resolved:
                    continue
            except Exception:
                pass
            rel = p.relative_to(repo_dir).as_posix()
            if not _should_include(rel, include):
                continue
            if _should_exclude(rel, exclude):
                continue
            zf.write(p, arcname=rel)
            n += 1
    return {"files": n, "bytes": int(out_path.stat().st_size), "path": out_path.as_posix()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-dir", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument("--include", action="append", default=[])
    ap.add_argument("--mode", default="")
    args = ap.parse_args()

    repo_dir = Path(str(args.repo_dir).strip()) if str(args.repo_dir).strip() else _repo_root()
    out = str(args.out).strip()
    if not out:
        out = str(Path(os.environ.get("TEMP", ".")) / f"quant-sosofl_deploy_{int(time.time())}.zip")
    out_path = Path(out)

    mode = str(args.mode or "").strip().lower()
    include = list(args.include or [])
    if not include and mode in {"runtime", "runtime_phasee", "phasee_runtime"}:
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

    exclude = list(args.exclude or [])
    if not exclude:
        exclude = [
            ".git*",
            ".venv*",
            "secrets*",
            "reports*",
            "**/__pycache__/*",
            "**/__pycache__/**",
        ]

    if include:
        rep = build_zip_allowlist(repo_dir, out_path, include=include, exclude=exclude)
    else:
        rep = build_zip(repo_dir, out_path, exclude)
    print(rep["path"])


if __name__ == "__main__":
    main()
