import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
import uuid
import fnmatch
from pathlib import Path


ROOT_DIR = Path(os.environ.get("MCP_ROOT", "/opt/quant-sosofl")).resolve()
MAX_READ_BYTES = int(os.environ.get("MCP_MAX_READ_BYTES", "1048576"))
MAX_GREP_BYTES = int(os.environ.get("MCP_MAX_GREP_BYTES", "2097152"))
MAX_WRITE_BYTES = int(os.environ.get("MCP_MAX_WRITE_BYTES", "1048576"))
SAFE_MODE = str(os.environ.get("MCP_SAFE_MODE", "1") or "1").strip().lower() not in {"0", "false", "no", "n"}
AUDIT_PATH = Path(os.environ.get("MCP_AUDIT_PATH", str(ROOT_DIR / ".mcp" / "mcp_audit.jsonl")))
SESSION_ID = str(os.environ.get("MCP_SESSION_ID", "") or "").strip() or str(uuid.uuid4())
ALLOW_PATHS = [
    Path(x.strip()).resolve()
    for x in str(os.environ.get("MCP_ALLOW_PATHS", "") or "").split(",")
    if x.strip()
]
JOURNALCTL_UNIT_ALLOWLIST = [
    x.strip()
    for x in str(os.environ.get("MCP_JOURNALCTL_UNITS", "quant-sosofl-*.service,quant-sosofl-*.timer") or "").split(",")
    if x.strip()
]


def _now_ms() -> int:
    return int(time.time() * 1000)


def _send(obj: dict):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _err(code: int, message: str, data=None) -> dict:
    e = {"code": int(code), "message": str(message)}
    if data is not None:
        e["data"] = data
    return e


def _ok(id_, result):
    _send({"jsonrpc": "2.0", "id": id_, "result": result})


def _fail(id_, code: int, message: str, data=None):
    _send({"jsonrpc": "2.0", "id": id_, "error": _err(code, message, data)})


def _notify(method: str, params=None):
    msg = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        msg["params"] = params
    _send(msg)


def _append_audit(event: dict):
    try:
        p = AUDIT_PATH
        if not p.is_absolute():
            p = (ROOT_DIR / p).resolve()
        if not (ROOT_DIR == p or ROOT_DIR in p.parents):
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        event2 = dict(event)
        event2["ts_ms"] = _now_ms()
        event2["session_id"] = SESSION_ID
        event2["safe_mode"] = SAFE_MODE
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event2, ensure_ascii=False) + "\n")
    except Exception:
        return


_SUSPECT_RE = re.compile(r"(API[_-]?KEY|SECRET|PASSPHRASE|TOKEN|PASSWORD)", re.IGNORECASE)


def _redact_text(s: str) -> str:
    t = str(s or "")
    if _SUSPECT_RE.search(t):
        return "<redacted>"
    if len(t) > 500:
        return t[:500] + "...[truncated]"
    return t


def _is_under(base: Path, p: Path) -> bool:
    return base == p or base in p.parents


def _client_path(p: Path) -> str:
    if _is_under(ROOT_DIR, p):
        return str(p.relative_to(ROOT_DIR)).replace("\\", "/")
    return str(p).replace("\\", "/")


def _safe_path(p: str) -> Path:
    if not isinstance(p, str) or not p.strip():
        raise ValueError("empty_path")
    raw = Path(p)
    if not raw.is_absolute():
        raw = ROOT_DIR / raw
    rp = raw.resolve()
    if _is_under(ROOT_DIR, rp):
        return rp
    for base in ALLOW_PATHS:
        try:
            if _is_under(base, rp):
                return rp
        except Exception:
            continue
    raise PermissionError("path_outside_root")


def _list_dir(args: dict) -> dict:
    p = _safe_path(str(args.get("path", "") or "."))
    if not p.exists() or not p.is_dir():
        raise FileNotFoundError("not_a_dir")
    items = []
    for child in sorted(p.iterdir(), key=lambda x: x.name.lower()):
        try:
            st = child.stat()
        except Exception:
            st = None
        items.append(
            {
                "name": child.name,
                "path": _client_path(child),
                "is_dir": child.is_dir(),
                "size": int(getattr(st, "st_size", 0) or 0),
                "mtime_ms": int(getattr(st, "st_mtime", 0) * 1000) if st else 0,
            }
        )
    return {"path": _client_path(p), "items": items}


def _read_file(args: dict) -> dict:
    p = _safe_path(str(args.get("path", "")))
    if not p.exists() or not p.is_file():
        raise FileNotFoundError("not_a_file")
    try:
        size = int(p.stat().st_size or 0)
    except Exception:
        size = 0
    offset = int(args.get("offset", 0) or 0)
    max_bytes = int(args.get("max_bytes", 0) or 0)
    if offset < 0:
        raise ValueError("offset_must_be_non_negative")
    if max_bytes <= 0:
        max_bytes = MAX_READ_BYTES
    max_bytes = min(max_bytes, MAX_READ_BYTES)
    if size > MAX_READ_BYTES and ("offset" not in args) and ("max_bytes" not in args):
        raise ValueError(f"file_too_large:size={size}")
    with p.open("rb") as f:
        if offset:
            f.seek(offset)
        b = f.read(max_bytes)
    try:
        text = b.decode("utf-8")
        encoding = "utf-8"
    except Exception:
        text = b.decode("utf-8", errors="replace")
        encoding = "utf-8-replace"
    return {
        "path": _client_path(p),
        "encoding": encoding,
        "offset": offset,
        "bytes_read": len(b),
        "text": text,
    }


def _tail_file(args: dict) -> dict:
    p = _safe_path(str(args.get("path", "")))
    if not p.exists() or not p.is_file():
        raise FileNotFoundError("not_a_file")
    max_lines = int(args.get("max_lines", 200) or 200)
    if max_lines <= 0:
        max_lines = 200
    max_lines = min(max_lines, 2000)
    max_bytes = int(args.get("max_bytes", 0) or 0)
    if max_bytes <= 0:
        max_bytes = MAX_READ_BYTES
    max_bytes = min(max_bytes, MAX_READ_BYTES)
    with p.open("rb") as f:
        f.seek(0, 2)
        end = f.tell()
        start = max(0, end - max_bytes)
        f.seek(start)
        b = f.read(end - start)
    try:
        text = b.decode("utf-8")
        encoding = "utf-8"
    except Exception:
        text = b.decode("utf-8", errors="replace")
        encoding = "utf-8-replace"
    lines = text.splitlines()
    tail_lines = lines[-max_lines:] if len(lines) > max_lines else lines
    out_text = "\n".join(tail_lines)
    if out_text and not out_text.endswith("\n"):
        out_text += "\n"
    return {
        "path": _client_path(p),
        "encoding": encoding,
        "max_lines": max_lines,
        "bytes_read": len(b),
        "text": out_text,
    }


def _grep_file(args: dict) -> dict:
    """Search for pattern in file and return matching lines."""
    p = _safe_path(str(args.get("path", "")))
    if not p.exists() or not p.is_file():
        raise FileNotFoundError("not_a_file")
    pattern = str(args.get("pattern", "") or "")
    if not pattern:
        raise ValueError("empty_pattern")
    max_lines = int(args.get("max_lines", 100) or 100)
    if max_lines <= 0:
        max_lines = 100
    max_lines = min(max_lines, 500)
    ignore_case = bool(args.get("ignore_case", False))
    max_bytes = int(args.get("max_bytes", 0) or 0)
    if max_bytes <= 0:
        max_bytes = MAX_GREP_BYTES
    max_bytes = min(max_bytes, 2 * 1024 * 1024)
    max_bytes = max(64 * 1024, max_bytes)
    max_windows = int(args.get("max_windows", 0) or 0)
    if max_windows <= 0:
        max_windows = 1
    max_windows = min(max_windows, 50)
    try:
        size = int(p.stat().st_size or 0)
    except Exception:
        size = 0
    truncated = False
    matches = []
    pat = pattern.lower() if ignore_case else pattern
    windows_scanned = 0
    searched_bytes = 0
    try:
        if size <= max_bytes:
            text = p.read_text(encoding="utf-8", errors="replace")
            for i, line in enumerate(text.splitlines(), 1):
                check = line.lower() if ignore_case else line
                if pat in check:
                    matches.append({"line_no": i, "text": line[:500], "window": 0})
                    if len(matches) >= max_lines:
                        break
            windows_scanned = 1
            searched_bytes = size
        else:
            truncated = True
            with p.open("rb") as f:
                f.seek(0, 2)
                end = f.tell()
                for w in range(max_windows):
                    win_end = max(0, end - w * max_bytes)
                    if win_end <= 0:
                        break
                    win_start = max(0, win_end - max_bytes)
                    f.seek(win_start)
                    b = f.read(win_end - win_start)
                    text = b.decode("utf-8", errors="replace")
                    lines = text.splitlines()
                    for i, line in enumerate(lines, 1):
                        check = line.lower() if ignore_case else line
                        if pat in check:
                            matches.append({"line_no": i, "text": line[:500], "window": w})
                            if len(matches) >= max_lines:
                                break
                    windows_scanned += 1
                    searched_bytes += int(win_end - win_start)
                    if len(matches) >= max_lines:
                        break
                    if win_start <= 0:
                        break
    except Exception as e:
        raise ValueError(f"read_error:{e}")
    return {
        "path": _client_path(p),
        "pattern": pattern,
        "ignore_case": ignore_case,
        "truncated": truncated,
        "file_size": size,
        "searched_bytes": min(size, searched_bytes if searched_bytes > 0 else max_bytes),
        "max_bytes": max_bytes,
        "max_windows": max_windows,
        "windows_scanned": windows_scanned,
        "match_count": len(matches),
        "matches": matches,
    }


def _systemctl_status(args: dict) -> dict:
    """Get systemd unit status (restricted to quant-sosofl-* units)."""
    unit = str(args.get("unit", "") or "").strip()
    if not unit:
        raise ValueError("empty_unit")
    # Validate unit name against allowlist
    if JOURNALCTL_UNIT_ALLOWLIST:
        ok_unit = any(fnmatch.fnmatch(unit, pat) for pat in JOURNALCTL_UNIT_ALLOWLIST)
        if not ok_unit:
            raise PermissionError("unit_not_allowed")
    else:
        # Default: only allow quant-sosofl-* units
        if not (unit.startswith("quant-sosofl-") and (unit.endswith(".service") or unit.endswith(".timer"))):
            raise PermissionError("unit_not_allowed")
    try:
        p = subprocess.run(
            ["systemctl", "status", unit, "--no-pager", "-l"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=10.0,
        )
        out = (p.stdout or "")[:10000]
        return {
            "unit": unit,
            "returncode": int(p.returncode),
            "active": p.returncode == 0,
            "output": out,
        }
    except subprocess.TimeoutExpired:
        raise ValueError("systemctl_timeout")
    except FileNotFoundError:
        raise ValueError("systemctl_not_found")


def _write_file(args: dict) -> dict:
    if SAFE_MODE:
        raise PermissionError("write_disabled_safe_mode")
    p = _safe_path(str(args.get("path", "")))
    text = args.get("text", "")
    if not isinstance(text, str):
        raise ValueError("text_must_be_string")
    b = text.encode("utf-8")
    if len(b) > MAX_WRITE_BYTES:
        raise ValueError("payload_too_large")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return {"path": _client_path(p), "bytes_written": len(b)}


def _apply_patch(args: dict) -> dict:
    if SAFE_MODE:
        raise PermissionError("patch_disabled_safe_mode")
    p = _safe_path(str(args.get("path", "")))
    patch_text = args.get("patch", "")
    if not isinstance(patch_text, str) or not patch_text.strip():
        raise ValueError("empty_patch")
    if not p.exists() or not p.is_file():
        raise FileNotFoundError("not_a_file")
    old = p.read_text(encoding="utf-8", errors="replace")
    a = old
    if patch_text.startswith("---") or patch_text.startswith("diff"):
        raise ValueError("unified_diff_not_supported")
    find = str(args.get("find", "") or "")
    replace = str(args.get("replace", "") or "")
    if find:
        if find not in a:
            raise ValueError("find_not_found")
        a = a.replace(find, replace, 1)
        p.write_text(a, encoding="utf-8")
        return {"path": _client_path(p), "mode": "replace_first", "changed": True}
    raise ValueError("unsupported_patch_mode")


def _run_command(args: dict) -> dict:
    cmd = args.get("command", "")
    if not isinstance(cmd, str) or not cmd.strip():
        raise ValueError("empty_command")
    timeout_sec = float(args.get("timeout_sec", 20.0) or 20.0)
    cwd = _safe_path(str(args.get("cwd", "") or "."))
    argv = shlex.split(cmd)
    if not argv:
        raise ValueError("empty_argv")

    exe = argv[0]
    allow_readonly = {
        "ls",
        "pwd",
        "cat",
        "tail",
        "head",
        "find",
        "grep",
        "journalctl",
    }
    allow_unsafe = {
        *allow_readonly,
        "python3",
        "python",
        "./.venv/bin/python",
        ".venv/bin/python",
        "sed",
        "awk",
    }
    allow = allow_readonly if SAFE_MODE else allow_unsafe
    if exe not in allow:
        raise PermissionError("command_not_allowed")

    for a in argv[1:]:
        if not isinstance(a, str) or not a.strip():
            continue
        if a.startswith("-"):
            continue
        try:
            ap = Path(a)
            if not ap.is_absolute():
                ap = (cwd / ap).resolve()
            if ap.exists():
                _safe_path(str(ap))
        except PermissionError:
            raise
        except Exception:
            continue
    if exe == "journalctl":
        if "-u" not in argv:
            raise PermissionError("journalctl_requires_unit")
        try:
            i = argv.index("-u")
            unit = str(argv[i + 1]).strip()
        except Exception:
            raise PermissionError("journalctl_requires_unit")
        if not unit:
            raise PermissionError("journalctl_requires_unit")
        if JOURNALCTL_UNIT_ALLOWLIST:
            ok_unit = any(fnmatch.fnmatch(unit, pat) for pat in JOURNALCTL_UNIT_ALLOWLIST)
            if not ok_unit:
                raise PermissionError("journalctl_unit_not_allowed")

    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT_DIR)
    p = subprocess.run(
        argv,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout_sec,
        env=env,
    )
    out = (p.stdout or "")
    if len(out) > 20000:
        out = out[:20000] + "\n...[truncated]\n"
    return {
        "returncode": int(p.returncode),
        "stdout": out,
        "cwd": _client_path(cwd),
    }


def _repo_update(args: dict) -> dict:
    timeout_sec = float(args.get("timeout_sec", 30.0) or 30.0)
    timeout_sec = max(5.0, min(timeout_sec, 120.0))
    root = ROOT_DIR
    git_dir = root / ".git"
    if not git_dir.exists() or not git_dir.is_dir():
        raise ValueError("not_a_git_repo")

    try:
        p0 = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_sec,
        )
        before = (p0.stdout or "").strip().splitlines()[-1] if p0.stdout else ""
    except subprocess.TimeoutExpired:
        raise ValueError("git_timeout")
    except FileNotFoundError:
        raise ValueError("git_not_found")

    try:
        p1 = subprocess.run(
            ["git", "pull", "--ff-only"],
            cwd=str(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_sec,
        )
        pull_out = (p1.stdout or "")[:2000]
        rc = int(p1.returncode)
    except subprocess.TimeoutExpired:
        raise ValueError("git_timeout")
    except FileNotFoundError:
        raise ValueError("git_not_found")

    try:
        p2 = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_sec,
        )
        after = (p2.stdout or "").strip().splitlines()[-1] if p2.stdout else ""
    except Exception:
        after = ""

    return {
        "ok": rc == 0,
        "returncode": rc,
        "root": str(root).replace("\\", "/"),
        "before": before,
        "after": after,
        "changed": bool(before and after and before != after),
        "stdout": pull_out,
    }


def _oneclick_run_json(script_name: str, argv: list[str], timeout_sec: float) -> dict:
    timeout_sec = float(timeout_sec or 12.0)
    timeout_sec = max(2.0, min(timeout_sec, 30.0))
    script = (ROOT_DIR / "tools" / script_name).resolve()
    if not script.exists() or not script.is_file():
        raise FileNotFoundError("oneclick_script_missing")
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT_DIR)
    p = subprocess.run(
        [sys.executable, str(script), *argv],
        cwd=str(ROOT_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=timeout_sec,
        env=env,
    )
    out = (p.stdout or "").strip()
    if p.returncode != 0:
        raise ValueError(f"oneclick_failed:rc={p.returncode}")
    try:
        obj = json.loads(out)
    except Exception:
        raise ValueError("oneclick_invalid_json")
    if not isinstance(obj, dict):
        raise ValueError("oneclick_invalid_payload")
    return obj


def _oneclick_status(args: dict) -> dict:
    output_dir = str(args.get("output_dir", "") or "").strip()
    if not output_dir:
        raise ValueError("empty_output_dir")
    return _oneclick_run_json("oneclick_status.py", ["--output-dir", output_dir, "--format", "json"], float(args.get("timeout_sec", 8.0) or 8.0))


def _oneclick_conclude(args: dict) -> dict:
    output_dir = str(args.get("output_dir", "") or "").strip()
    if not output_dir:
        raise ValueError("empty_output_dir")
    return _oneclick_run_json(
        "oneclick_conclude.py",
        ["--output-dir", output_dir, "--format", "json", "--no-run-conclude"],
        float(args.get("timeout_sec", 8.0) or 8.0),
    )


def _oneclick_resume_check(args: dict) -> dict:
    output_dir = str(args.get("output_dir", "") or "").strip()
    if not output_dir:
        raise ValueError("empty_output_dir")
    argv = ["--output-dir", output_dir, "--format", "json"]
    if "window_sec" in args:
        argv += ["--window-sec", str(int(args.get("window_sec") or 0))]
    if "probe_max_age_sec" in args:
        argv += ["--probe-max-age-sec", str(int(args.get("probe_max_age_sec") or 0))]
    if "gate_max_age_sec" in args:
        argv += ["--gate-max-age-sec", str(int(args.get("gate_max_age_sec") or 0))]
    require_gate = args.get("require_gate", True)
    if require_gate is False:
        argv.append("--no-require-gate")
    return _oneclick_run_json("oneclick_resume.py", argv, float(args.get("timeout_sec", 10.0) or 10.0))


def _oneclick_bundle(args: dict) -> dict:
    output_dir = str(args.get("output_dir", "") or "").strip()
    if not output_dir:
        raise ValueError("empty_output_dir")
    argv = ["--output-dir", output_dir, "--format", "json", "--no-run-conclude"]
    return _oneclick_run_json("oneclick_bundle.py", argv, float(args.get("timeout_sec", 12.0) or 12.0))


TOOLS_SAFE = [
    {
        "name": "fs_list",
        "description": "List directory entries under repo root or allowlisted paths.",
        "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    },
    {
        "name": "fs_read",
        "description": "Read a UTF-8 text file under repo root or allowlisted paths.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "offset": {"type": "integer"}, "max_bytes": {"type": "integer"}},
            "required": ["path"],
        },
    },
    {
        "name": "fs_tail",
        "description": "Read the tail of a UTF-8 text file under repo root or allowlisted paths.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "max_lines": {"type": "integer"}, "max_bytes": {"type": "integer"}},
            "required": ["path"],
        },
    },
    {
        "name": "fs_grep",
        "description": "Search for pattern in a file and return matching lines.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "pattern": {"type": "string"},
                "max_lines": {"type": "integer"},
                "max_bytes": {"type": "integer"},
                "max_windows": {"type": "integer"},
                "ignore_case": {"type": "boolean"},
            },
            "required": ["path", "pattern"],
        },
    },
    {
        "name": "systemctl_status",
        "description": "Get systemd unit status (restricted to quant-sosofl-* units).",
        "inputSchema": {
            "type": "object",
            "properties": {"unit": {"type": "string"}},
            "required": ["unit"],
        },
    },
    {
        "name": "run",
        "description": "Run an allowlisted command under repo root.",
        "inputSchema": {
            "type": "object",
            "properties": {"command": {"type": "string"}, "cwd": {"type": "string"}, "timeout_sec": {"type": "number"}},
            "required": ["command"],
        },
    },
    {
        "name": "oneclick_status",
        "description": "Phase E oneclick status (read-only, returns JSON).",
        "inputSchema": {
            "type": "object",
            "properties": {"output_dir": {"type": "string"}, "timeout_sec": {"type": "number"}},
            "required": ["output_dir"],
        },
    },
    {
        "name": "oneclick_conclude",
        "description": "Phase E oneclick conclude (read-only, returns JSON; never runs conclude).",
        "inputSchema": {
            "type": "object",
            "properties": {"output_dir": {"type": "string"}, "timeout_sec": {"type": "number"}},
            "required": ["output_dir"],
        },
    },
    {
        "name": "oneclick_resume_check",
        "description": "Phase E oneclick resume check (read-only, returns JSON; never applies ops_pause).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "output_dir": {"type": "string"},
                "window_sec": {"type": "integer"},
                "probe_max_age_sec": {"type": "integer"},
                "require_gate": {"type": "boolean"},
                "gate_max_age_sec": {"type": "integer"},
                "timeout_sec": {"type": "number"},
            },
            "required": ["output_dir"],
        },
    },
    {
        "name": "oneclick_bundle",
        "description": "Phase E oneclick bundle (read-only, returns JSON; status+conclude+resume_check).",
        "inputSchema": {
            "type": "object",
            "properties": {"output_dir": {"type": "string"}, "timeout_sec": {"type": "number"}},
            "required": ["output_dir"],
        },
    },
    {
        "name": "repo_update",
        "description": "Update the repo root via 'git pull --ff-only' (fixed command).",
        "inputSchema": {
            "type": "object",
            "properties": {"timeout_sec": {"type": "number"}},
        },
    },
]

TOOLS_UNSAFE = [
    *TOOLS_SAFE[:-1],
    {
        "name": "fs_write",
        "description": "Write a UTF-8 text file under repo root.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "text": {"type": "string"}},
            "required": ["path", "text"],
        },
    },
    {
        "name": "fs_patch",
        "description": "Patch a file by replacing the first occurrence of a string.",
        "inputSchema": {
            "type": "object",
            "properties": {"path": {"type": "string"}, "find": {"type": "string"}, "replace": {"type": "string"}},
            "required": ["path", "find", "replace"],
        },
    },
    {
        "name": "run",
        "description": "Run an allowlisted command under repo root.",
        "inputSchema": {
            "type": "object",
            "properties": {"command": {"type": "string"}, "cwd": {"type": "string"}, "timeout_sec": {"type": "number"}},
            "required": ["command"],
        },
    },
    {
        "name": "repo_update",
        "description": "Update the repo root via 'git pull --ff-only' (fixed command).",
        "inputSchema": {
            "type": "object",
            "properties": {"timeout_sec": {"type": "number"}},
        },
    },
]


def _tools_list() -> dict:
    return {"tools": TOOLS_SAFE if SAFE_MODE else TOOLS_UNSAFE}


def _tools_call(params: dict) -> dict:
    name = str(params.get("name", "") or "")
    args = params.get("arguments", {}) if isinstance(params.get("arguments", {}), dict) else {}
    if SAFE_MODE and name in {"fs_write", "fs_patch"}:
        raise PermissionError("write_disabled_safe_mode")
    if name == "fs_list":
        return {"content": [{"type": "text", "text": json.dumps(_list_dir(args), ensure_ascii=False, indent=2)}]}
    if name == "fs_read":
        return {"content": [{"type": "text", "text": json.dumps(_read_file(args), ensure_ascii=False)}]}
    if name == "fs_tail":
        return {"content": [{"type": "text", "text": json.dumps(_tail_file(args), ensure_ascii=False)}]}
    if name == "fs_grep":
        return {"content": [{"type": "text", "text": json.dumps(_grep_file(args), ensure_ascii=False)}]}
    if name == "systemctl_status":
        return {"content": [{"type": "text", "text": json.dumps(_systemctl_status(args), ensure_ascii=False)}]}
    if name == "fs_write":
        return {"content": [{"type": "text", "text": json.dumps(_write_file(args), ensure_ascii=False)}]}
    if name == "fs_patch":
        return {"content": [{"type": "text", "text": json.dumps(_apply_patch(args), ensure_ascii=False)}]}
    if name == "run":
        return {"content": [{"type": "text", "text": json.dumps(_run_command(args), ensure_ascii=False)}]}
    if name == "oneclick_status":
        return {"content": [{"type": "text", "text": json.dumps(_oneclick_status(args), ensure_ascii=False)}]}
    if name == "oneclick_conclude":
        return {"content": [{"type": "text", "text": json.dumps(_oneclick_conclude(args), ensure_ascii=False)}]}
    if name == "oneclick_resume_check":
        return {"content": [{"type": "text", "text": json.dumps(_oneclick_resume_check(args), ensure_ascii=False)}]}
    if name == "oneclick_bundle":
        return {"content": [{"type": "text", "text": json.dumps(_oneclick_bundle(args), ensure_ascii=False)}]}
    if name == "repo_update":
        return {"content": [{"type": "text", "text": json.dumps(_repo_update(args), ensure_ascii=False)}]}
    raise ValueError("unknown_tool")


def _resources_list() -> dict:
    return {"resources": []}


def _prompts_list() -> dict:
    return {"prompts": []}



def main():
    global SAFE_MODE, ROOT_DIR, AUDIT_PATH
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--unsafe", action="store_true")
    ap.add_argument("--root", default="")
    ap.add_argument("--audit-path", default="")
    args, _ = ap.parse_known_args()
    if args.unsafe:
        SAFE_MODE = False
    if str(args.root or "").strip():
        ROOT_DIR = Path(str(args.root)).resolve()
    if str(args.audit_path or "").strip():
        AUDIT_PATH = Path(str(args.audit_path))

    initialized = False
    should_exit = False
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        if not isinstance(msg, dict):
            continue
        method = str(msg.get("method", "") or "")
        id_ = msg.get("id", None)
        params = msg.get("params", {}) if isinstance(msg.get("params", {}), dict) else {}

        try:
            if id_ is not None:
                _append_audit({"kind": "request", "id": id_, "method": method})
            if method == "initialize":
                _ok(
                    id_,
                    {
                        "protocolVersion": str(params.get("protocolVersion", "2024-11-05")),
                        "capabilities": {"tools": {}, "resources": {}, "prompts": {}, "logging": {}},
                        "serverInfo": {"name": "quant-sosofl-mcp", "version": "0.1.0"},
                    },
                )
                initialized = True
                _append_audit({"kind": "initialize", "id": id_, "root": str(ROOT_DIR).replace("\\", "/")})
                if str(os.environ.get("MCP_START_LOG", "") or "").strip() in {"1", "true", "TRUE", "yes", "YES"}:
                    _notify(
                        "mcp/log",
                        {"ts_ms": _now_ms(), "level": "info", "message": f"mcp_server online root={str(ROOT_DIR)}"},
                    )
                continue
            if method == "notifications/initialized":
                continue
            if method == "shutdown":
                _ok(id_, None)
                continue
            if method == "exit":
                should_exit = True
                if id_ is not None:
                    _ok(id_, None)
                break
            if method == "logging/setLevel":
                _ok(id_, None)
                continue
            if method == "tools/list":
                _ok(id_, _tools_list())
                _append_audit({"kind": "tools_list", "id": id_})
                continue
            if method == "tools/call":
                tname = str(params.get("name", "") or "")
                targs = params.get("arguments", {}) if isinstance(params.get("arguments", {}), dict) else {}
                audit_args = {}
                if tname in {"fs_list", "fs_read", "fs_write", "fs_patch", "fs_tail", "fs_grep"}:
                    audit_args["path"] = _redact_text(str(targs.get("path", "") or ""))
                if tname == "fs_grep":
                    audit_args["pattern"] = _redact_text(str(targs.get("pattern", "") or ""))
                if tname == "systemctl_status":
                    audit_args["unit"] = str(targs.get("unit", "") or "")
                if tname == "run":
                    audit_args["command"] = _redact_text(str(targs.get("command", "") or ""))
                if tname.startswith("oneclick_"):
                    audit_args["output_dir"] = _redact_text(str(targs.get("output_dir", "") or ""))
                _append_audit({"kind": "tool_call", "id": id_, "tool": tname, "args": audit_args})
                res = _tools_call(params)
                _ok(id_, res)
                continue
            if method == "resources/list":
                _ok(id_, _resources_list())
                continue
            if method == "prompts/list":
                _ok(id_, _prompts_list())
                continue
            if id_ is not None:
                _fail(id_, -32601, "Method not found")
        except PermissionError as e:
            if id_ is not None:
                _fail(id_, -32001, "Permission denied", str(e))
                _append_audit({"kind": "error", "id": id_, "method": method, "error": "permission", "detail": str(e)})
        except FileNotFoundError as e:
            if id_ is not None:
                _fail(id_, -32004, "Not found", str(e))
                _append_audit({"kind": "error", "id": id_, "method": method, "error": "not_found", "detail": str(e)})
        except Exception as e:
            if id_ is not None:
                _fail(id_, -32602, "Invalid params", str(e))
                _append_audit({"kind": "error", "id": id_, "method": method, "error": "invalid_params", "detail": str(e)})

    if initialized and should_exit:
        return


if __name__ == "__main__":
    main()

