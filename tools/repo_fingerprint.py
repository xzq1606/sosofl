import argparse
import hashlib
import os
from pathlib import Path


def _sha256_hex_bytes(data: bytes) -> str:
    h = hashlib.sha256()
    h.update(data)
    return h.hexdigest()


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


def iter_fingerprint_files(repo_dir: Path) -> list[Path]:
    repo_dir = repo_dir.resolve()
    include: list[Path] = []

    for p in repo_dir.rglob("*.py"):
        try:
            rel = p.relative_to(repo_dir)
        except Exception:
            continue
        if len(rel.parts) > 3:
            continue
        include.append(p)

    for sub in [repo_dir / "deploy" / "systemd", repo_dir / "scripts"]:
        if not sub.exists():
            continue
        for p in sub.rglob("*"):
            if p.is_file():
                include.append(p)

    req = repo_dir / "requirements.txt"
    if req.exists():
        include.append(req)

    uniq: dict[str, Path] = {}
    for p in include:
        try:
            rel = p.relative_to(repo_dir).as_posix()
        except Exception:
            rel = str(p)
        uniq[rel] = p
    return [uniq[k] for k in sorted(uniq.keys())]


def compute_content_hash(repo_dir: Path) -> tuple[str, int]:
    files = iter_fingerprint_files(repo_dir)
    lines: list[bytes] = []
    for p in files:
        rel = p.relative_to(repo_dir).as_posix()
        try:
            fh = _sha256_hex_file(p)
        except Exception:
            fh = "error"
        lines.append(f"{fh}  {rel}\n".encode("utf-8", errors="ignore"))
    data = b"".join(lines)
    return _sha256_hex_bytes(data), len(files)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-dir", default="")
    args = ap.parse_args()

    repo_dir = Path(str(args.repo_dir).strip()) if str(args.repo_dir).strip() else _repo_root()
    h, n = compute_content_hash(repo_dir)
    print(h)
    os.environ["REPO_CONTENT_HASH"] = h
    os.environ["REPO_CONTENT_HASH_FILES"] = str(n)


if __name__ == "__main__":
    main()

