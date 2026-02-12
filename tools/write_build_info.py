import argparse
import json
import sys
import time
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.repo_fingerprint import compute_content_hash


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-dir", default=".")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--also-write-repo-root", action="store_true")
    args = ap.parse_args()

    repo_dir = Path(args.repo_dir).resolve()
    out_dir = Path(args.output_dir).resolve() if args.output_dir else None

    content_hash, file_count = compute_content_hash(repo_dir)
    payload = {"ts_ms": int(time.time() * 1000), "content_hash": content_hash, "file_count": int(file_count)}

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "build_info.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if bool(args.also_write_repo_root):
        (repo_dir / "build_info.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
