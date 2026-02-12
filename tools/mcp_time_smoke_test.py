import argparse
import json
import subprocess
import threading
import time
from queue import Empty, Queue


def _start_reader(proc: subprocess.Popen):
    out_q: Queue[str] = Queue()
    err_q: Queue[str] = Queue()

    def _pump(stream, q: Queue[str]):
        try:
            while True:
                line = stream.readline() if stream else ""
                if not line:
                    break
                q.put(line)
        except Exception:
            pass

    t_out = threading.Thread(target=_pump, args=(proc.stdout, out_q), daemon=True)
    t_err = threading.Thread(target=_pump, args=(proc.stderr, err_q), daemon=True)
    t_out.start()
    t_err.start()
    return out_q, err_q


def _read_json_line(proc: subprocess.Popen, out_q: Queue[str], err_q: Queue[str], timeout_sec: float) -> dict:
    t0 = time.time()
    while True:
        if proc.poll() is not None:
            err_tail = []
            try:
                while True:
                    err_tail.append(err_q.get_nowait().rstrip("\n"))
            except Empty:
                pass
            raise RuntimeError(f"server_closed returncode={proc.returncode} stderr_tail={err_tail[-20:]}")

        remaining = timeout_sec - (time.time() - t0)
        if remaining <= 0:
            err_tail = []
            try:
                while True:
                    err_tail.append(err_q.get_nowait().rstrip("\n"))
            except Empty:
                pass
            raise TimeoutError(f"timeout_waiting_for_response stderr_tail={err_tail[-20:]}")

        try:
            line = out_q.get(timeout=min(0.2, remaining))
        except Empty:
            continue

        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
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
    ap.add_argument("--timezone", default="UTC")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    args = ap.parse_args()

    cmd = list(args.cmd or [])
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        raise SystemExit("Usage: python tools/mcp_time_smoke_test.py -- <command...>")

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        out_q, err_q = _start_reader(proc)
        _send(
            proc,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "time-smoke", "version": "0"}},
            },
        )
        r1 = _read_json_line(proc, out_q, err_q, args.timeout_sec)
        if r1.get("id") != 1 or "result" not in r1:
            raise RuntimeError(f"bad_initialize_response={r1}")

        _send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

        _send(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        r2 = _read_json_line(proc, out_q, err_q, args.timeout_sec)
        if r2.get("id") != 2 or "result" not in r2:
            raise RuntimeError(f"bad_tools_list_response={r2}")

        tools = (r2.get("result") or {}).get("tools") or []
        tool_names = {t.get("name") for t in tools if isinstance(t, dict)}
        if "get_current_time" not in tool_names:
            raise RuntimeError(f"get_current_time_not_found tools={sorted(n for n in tool_names if n)}")

        _send(
            proc,
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_current_time", "arguments": {"timezone": args.timezone}}},
        )
        r3 = _read_json_line(proc, out_q, err_q, args.timeout_sec)
        if r3.get("id") != 3 or "result" not in r3:
            raise RuntimeError(f"bad_get_current_time_response={r3}")

        _send(proc, {"jsonrpc": "2.0", "id": 4, "method": "shutdown", "params": {}})
        r4 = _read_json_line(proc, out_q, err_q, args.timeout_sec)
        if r4.get("id") != 4:
            raise RuntimeError(f"bad_shutdown_response={r4}")

        _send(proc, {"jsonrpc": "2.0", "method": "exit"})

        time.sleep(0.2)
        proc.stdin.close() if proc.stdin else None
        try:
            proc.wait(timeout=2.0)
        except Exception:
            proc.kill()

        print("MCP_TIME_SMOKE_TEST PASS")
        raise SystemExit(0)
    finally:
        try:
            if proc.poll() is None:
                proc.kill()
        except Exception:
            pass


if __name__ == "__main__":
    main()
