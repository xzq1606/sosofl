import importlib
import json
import os
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _ok(result: dict, name: str):
    result["checks"][name] = {"ok": True}


def _fail(result: dict, name: str, detail: str):
    result["checks"][name] = {"ok": False, "detail": str(detail)}
    result["ok"] = False


def main() -> int:
    root = Path(os.environ.get("MCP_ROOT", "/opt/quant-sosofl")).resolve()
    result = {"ts_ms": _now_ms(), "ok": True, "root": str(root), "checks": {}}

    os.environ["MCP_ROOT"] = str(root)
    os.environ.setdefault("MCP_MAX_READ_BYTES", "1048576")
    os.environ.setdefault("MCP_JOURNALCTL_UNITS", "quant-sosofl-*.service,quant-sosofl-*.timer")

    test_dir = root / ".mcp_tmp"
    test_dir.mkdir(parents=True, exist_ok=True)
    test_file = test_dir / f"mcp_selfcheck_{_now_ms()}.txt"
    test_file.write_text("line1\nline2\nline3\n", encoding="utf-8")

    try:
        os.environ["MCP_SAFE_MODE"] = "1"
        import tools.mcp_server as m

        importlib.reload(m)

        try:
            m._safe_path((root.parent / "outside.txt").as_posix())
            _fail(result, "path_sandbox", "expected PermissionError")
        except PermissionError:
            _ok(result, "path_sandbox")

        try:
            out = m._read_file({"path": str(test_file.relative_to(root)), "offset": 0, "max_bytes": 5})
            if int(out.get("bytes_read", 0) or 0) <= 5:
                _ok(result, "fs_read_range")
            else:
                _fail(result, "fs_read_range", "bytes_read_exceeds_limit")
        except Exception as e:
            _fail(result, "fs_read_range", str(e))

        try:
            out = m._tail_file({"path": str(test_file.relative_to(root)), "max_lines": 2})
            if "line2" in str(out.get("text", "")) and "line3" in str(out.get("text", "")):
                _ok(result, "fs_tail")
            else:
                _fail(result, "fs_tail", "tail_content_unexpected")
        except Exception as e:
            _fail(result, "fs_tail", str(e))

        try:
            out = m._grep_file({"path": str(test_file.relative_to(root)), "pattern": "line2", "ignore_case": False, "max_lines": 10})
            if int(out.get("match_count", 0) or 0) >= 1:
                _ok(result, "fs_grep")
            else:
                _fail(result, "fs_grep", "no_match")
        except Exception as e:
            _fail(result, "fs_grep", str(e))

        big_file = test_dir / f"mcp_selfcheck_big_{_now_ms()}.txt"
        try:
            big_file.write_text(("A" * (3 * 1024 * 1024)) + "\nNEEDLE\n", encoding="utf-8")
            out = m._grep_file({"path": str(big_file.relative_to(root)), "pattern": "NEEDLE", "ignore_case": False, "max_lines": 10})
            if bool(out.get("truncated") is True) and int(out.get("match_count", 0) or 0) >= 1:
                _ok(result, "fs_grep_large_file_tail")
            else:
                _fail(result, "fs_grep_large_file_tail", f"unexpected:{out}")
        except Exception as e:
            _fail(result, "fs_grep_large_file_tail", str(e))
        finally:
            try:
                big_file.unlink(missing_ok=True)
            except Exception:
                pass

        big_file2 = test_dir / f"mcp_selfcheck_big2_{_now_ms()}.txt"
        try:
            prefix = ("A" * (1024 * 1024)) + "\nNEEDLE\n"
            body = "B" * (5 * 1024 * 1024)
            big_file2.write_text(prefix + body, encoding="utf-8")
            out = m._grep_file(
                {
                    "path": str(big_file2.relative_to(root)),
                    "pattern": "NEEDLE",
                    "ignore_case": False,
                    "max_lines": 10,
                    "max_bytes": 1024 * 1024,
                    "max_windows": 8,
                }
            )
            if bool(out.get("truncated") is True) and int(out.get("match_count", 0) or 0) >= 1 and int(out.get("windows_scanned", 0) or 0) > 1:
                _ok(result, "fs_grep_large_file_backscan")
            else:
                _fail(result, "fs_grep_large_file_backscan", f"unexpected:{out}")
        except Exception as e:
            _fail(result, "fs_grep_large_file_backscan", str(e))
        finally:
            try:
                big_file2.unlink(missing_ok=True)
            except Exception:
                pass

        try:
            m._run_command({"command": "python -c \"print(1)\""})
            _fail(result, "safe_mode_run_blocks_python", "expected PermissionError")
        except PermissionError:
            _ok(result, "safe_mode_run_blocks_python")
        except Exception as e:
            _fail(result, "safe_mode_run_blocks_python", str(e))

        try:
            res = m._run_command({"command": f"cat {shlex_quote(str(test_file))}", "cwd": str(test_dir)})
            if int(res.get("returncode", 1)) == 0:
                _ok(result, "safe_mode_run_allows_cat")
            else:
                _fail(result, "safe_mode_run_allows_cat", f"returncode={res.get('returncode')}")
        except Exception as e:
            _fail(result, "safe_mode_run_allows_cat", str(e))

        try:
            m._run_command({"command": "journalctl -u quant-sosofl-phasee-executor-loop.service -n 1 --no-pager"})
            _ok(result, "journalctl_allowed_unit")
        except Exception as e:
            _fail(result, "journalctl_allowed_unit", str(e))

        try:
            m._run_command({"command": "journalctl -u evil.service -n 1 --no-pager"})
            _fail(result, "journalctl_blocks_other_units", "expected PermissionError")
        except PermissionError:
            _ok(result, "journalctl_blocks_other_units")
        except Exception as e:
            _fail(result, "journalctl_blocks_other_units", str(e))

        try:
            out = m._systemctl_status({"unit": "quant-sosofl-phasee-executor-loop.service"})
            if "output" in out:
                _ok(result, "systemctl_status")
            else:
                _fail(result, "systemctl_status", "missing_output")
        except Exception as e:
            _fail(result, "systemctl_status", str(e))
    except Exception as e:
        result["ok"] = False
        result["error"] = str(e)
    finally:
        try:
            test_file.unlink(missing_ok=True)
        except Exception:
            pass
        try:
            test_dir.rmdir()
        except Exception:
            pass

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 2


def shlex_quote(s: str) -> str:
    s = str(s)
    if not s:
        return "''"
    if all(c.isalnum() or c in "._/-" for c in s):
        return s
    return "'" + s.replace("'", "'\"'\"'") + "'"


if __name__ == "__main__":
    raise SystemExit(main())
