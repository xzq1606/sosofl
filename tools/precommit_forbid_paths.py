from __future__ import annotations

import fnmatch
import subprocess
import sys


def _git_staged_paths() -> list[str]:
    p = subprocess.run(
        ["git", "diff", "--cached", "--name-status", "-z"],
        capture_output=True,
        check=False,
    )
    b = p.stdout or b""
    out: list[str] = []
    parts = [x for x in b.split(b"\x00") if x]
    i = 0
    while i < len(parts):
        head = parts[i]
        i += 1
        try:
            hs = head.decode("utf-8", errors="replace")
        except Exception:
            continue
        status = hs.split("\t", 1)[0].strip().upper()
        if status.startswith("D"):
            if i < len(parts):
                i += 1
            continue
        if status.startswith("R") or status.startswith("C"):
            if i + 1 <= len(parts) - 1:
                i += 1
                newp = parts[i]
                i += 1
                try:
                    out.append(newp.decode("utf-8", errors="replace").strip())
                except Exception:
                    pass
            continue
        if i < len(parts):
            path = parts[i]
            i += 1
            try:
                out.append(path.decode("utf-8", errors="replace").strip())
            except Exception:
                continue
    return out


def _match_any(path: str, patterns: list[str]) -> bool:
    p = path.replace("\\", "/")
    for pat in patterns:
        if fnmatch.fnmatch(p, pat):
            return True
    return False


def main(argv: list[str] | None = None) -> int:
    bad_prefixes = [
        "logs/**",
        "reports" + "/**",
        "reports_testnet/**",
        "reports_mainnet/**",
        ".site/**",
        ".tmp/**",
        ".tmp_staging/**",
        ".tmp_staging2/**",
        ".mcp/**",
        "release_artifacts/**",
    ]
    bad_globs = [
        "*.tgz",
        "*.tar",
        "*.zip",
        "*.pdf",
    ]
    allow_globs = [
        "docs/binance_secrets.example.json",
        "secrets/*.example.*",
        "docs/trae_history_*",
        "docs/trae_history_*_ingested.*",
    ]
    paths = _git_staged_paths()
    violations: list[str] = []
    for p in paths:
        if _match_any(p, allow_globs):
            continue
        if _match_any(p, bad_prefixes) or _match_any(p, bad_globs):
            violations.append(p)

    if violations:
        sys.stdout.write("PRECOMMIT_FORBID_PATHS FAIL\n")
        for v in violations[:200]:
            sys.stdout.write(f"- {v}\n")
        return 2
    sys.stdout.write("PRECOMMIT_FORBID_PATHS OK\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
