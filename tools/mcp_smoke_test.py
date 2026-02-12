import argparse
import json
import subprocess
import sys
import time


def _read_json_line(proc: subprocess.Popen, timeout_sec: float) -> dict:
    t0 = time.time()
    buf = ""
    while True:
        if time.time() - t0 > timeout_sec:
            raise TimeoutError("timeout_waiting_for_response")
        line = proc.stdout.readline() if proc.stdout else ""
        if not line:
            rc = proc.poll()
            raise RuntimeError(f"server_closed returncode={rc}")
        buf = line.strip()
        if not buf:
            continue
        try:
            obj = json.loads(buf)
        except Exception:
            continue
        if isinstance(obj, dict):
            return obj


def _send(proc: subprocess.Popen, obj: dict):
    data = json.dumps(obj, ensure_ascii=False) + "\n"
    if not proc.stdin:
        raise RuntimeError("no_stdin")
    proc.stdin.write(data)
    proc.stdin.flush()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout-sec", type=float, default=10.0)
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args()

    cmd = list(args.cmd or [])
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        raise SystemExit("Usage: python tools/mcp_smoke_test.py -- <command...>")

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        _send(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "smoke", "version": "0"}},
            },
        )
        r1 = _read_json_line(proc, args.timeout_sec)
        if r1.get("id") != 1 or "result" not in r1:
            raise RuntimeError(f"bad_initialize_response={r1}")

        _send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

        _send(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        r2 = _read_json_line(proc, args.timeout_sec)
        if r2.get("id") != 2 or "result" not in r2:
            raise RuntimeError(f"bad_tools_list_response={r2}")

        _send(proc, {"jsonrpc": "2.0", "id": 3, "method": "resources/list", "params": {}})
        r3 = _read_json_line(proc, args.timeout_sec)
        if r3.get("id") != 3:
            raise RuntimeError(f"bad_resources_list_response={r3}")

        _send(proc, {"jsonrpc": "2.0", "id": 4, "method": "prompts/list", "params": {}})
        r4 = _read_json_line(proc, args.timeout_sec)
        if r4.get("id") != 4:
            raise RuntimeError(f"bad_prompts_list_response={r4}")

        _send(proc, {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "fs_list", "arguments": {"path": "."}}})
        r5 = _read_json_line(proc, args.timeout_sec)
        if r5.get("id") != 5:
            raise RuntimeError(f"bad_tools_call_response={r5}")

        _send(proc, {"jsonrpc": "2.0", "id": 6, "method": "shutdown", "params": {}})
        _ = _read_json_line(proc, args.timeout_sec)
        _send(proc, {"jsonrpc": "2.0", "method": "exit"})

        time.sleep(0.2)
        proc.stdin.close() if proc.stdin else None
        try:
            proc.wait(timeout=2.0)
        except Exception:
            proc.kill()

        print("MCP_SMOKE_TEST PASS")
        raise SystemExit(0)
    finally:
        try:
            if proc.poll() is None:
                proc.kill()
        except Exception:
            pass


if __name__ == "__main__":
    main()

