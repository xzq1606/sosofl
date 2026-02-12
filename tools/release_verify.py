import argparse
import hashlib
import json
from pathlib import Path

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


def _read_sha256sum(path: Path) -> list[tuple[str, str]]:
    lines = []
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        s = raw.strip()
        if not s:
            continue
        if "  " not in s:
            continue
        h, p = s.split("  ", 1)
        h = h.strip()
        p = p.strip()
        if not h or not p:
            continue
        lines.append((h, p))
    return lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo-dir", default=".")
    ap.add_argument("--sha256sum", default="")
    ap.add_argument("--write-report", default="")
    args = ap.parse_args(argv)

    repo_dir = Path(args.repo_dir).resolve()
    sha_path = Path(args.sha256sum).resolve() if str(args.sha256sum).strip() else (repo_dir / "sha256sum.txt")
    if not sha_path.exists():
        raise SystemExit(f"sha256sum.txt not found: {sha_path.as_posix()}")

    expected = _read_sha256sum(sha_path)
    exp_map: dict[str, str] = {}
    for h, p in expected:
        exp_map[p] = h

    report: dict[str, object] = {
        "repo_dir": repo_dir.as_posix(),
        "sha256sum": sha_path.as_posix(),
        "ok": True,
        "checks": [],
        "mismatches": [],
        "missing": [],
        "skipped": [],
    }

    if "REPO_CONTENT_HASH" in exp_map:
        got_hash, file_count = compute_content_hash(repo_dir)
        exp_hash = exp_map["REPO_CONTENT_HASH"]
        ok = got_hash == exp_hash
        report["checks"].append({"kind": "repo_content_hash", "expected": exp_hash, "got": got_hash, "file_count": int(file_count), "ok": ok})
        if not ok:
            report["ok"] = False

    for rel, exp_h in sorted(exp_map.items()):
        if rel == "REPO_CONTENT_HASH":
            continue
        p = repo_dir / rel
        if not p.exists():
            if rel.lower().endswith(".zip") and ("/" not in rel) and ("\\" not in rel):
                report["skipped"].append({"path": rel, "reason": "zip_not_present_on_repo_dir"})
                continue
            report["missing"].append({"path": rel})
            report["ok"] = False
            continue
        if not p.is_file():
            report["missing"].append({"path": rel, "reason": "not_a_file"})
            report["ok"] = False
            continue
        got = _sha256_hex_file(p)
        ok = got == exp_h
        if not ok:
            report["mismatches"].append({"path": rel, "expected": exp_h, "got": got})
            report["ok"] = False

    if str(args.write_report).strip():
        out = Path(args.write_report).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if bool(report["ok"]) else 2


if __name__ == "__main__":
    raise SystemExit(main())
