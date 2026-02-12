import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if os.name == "nt":
            p = subprocess.run(
                ["powershell", "-NoProfile", "-Command", f"Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue | Out-Null"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return int(p.returncode) == 0
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _read_lock_payload(lock_path: Path) -> dict | None:
    try:
        raw = lock_path.read_text(encoding="utf-8", errors="ignore").strip()
        if not raw:
            return None
        try:
            obj = json.loads(raw.splitlines()[0])
            return obj if isinstance(obj, dict) else {"raw": raw}
        except Exception:
            return {"raw": raw}
    except Exception:
        return None


def _linux_lock_held(lock_path: Path) -> tuple[bool, str]:
    try:
        from tools.single_instance import try_check_flock_held

        held, reason = try_check_flock_held(lock_path)
        return bool(held), str(reason)
    except Exception:
        return False, "ERROR"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--lock-dir", default="", help="override LOCK_DIR")
    p.add_argument("--json", action="store_true")
    p.add_argument("--payload", action="store_true")
    args = p.parse_args(argv)

    try:
        from tools.runtime_env import get_lock_dir

        lock_dir = args.lock_dir.strip() or get_lock_dir()
    except Exception:
        lock_dir = args.lock_dir.strip() or ".locks"

    base = Path(lock_dir)
    lock_names = [
        "supervisor.lock",
        "executor_loop.lock",
        "fast_gate.lock",
        "daily_status.lock",
        "auto_remediate.lock",
        "binance_change_watch.lock",
        "testnet_smoke.lock",
    ]

    items: list[dict] = []
    for name in lock_names:
        lp = base / name
        payload = _read_lock_payload(lp) if args.payload else None
        item = {"lock": name, "path": lp.as_posix(), "exists": lp.exists()}
        if os.name != "nt":
            held, reason = _linux_lock_held(lp)
            item["held"] = held
            item["reason"] = reason
        else:
            item["held"] = None
            item["reason"] = "N/A"
        if payload is not None:
            item["payload"] = payload
            pid = 0
            try:
                pid = int(payload.get("pid", 0) or 0) if isinstance(payload, dict) else 0
            except Exception:
                pid = 0
            if pid > 0:
                item["pid_alive"] = _pid_alive(pid)
        items.append(item)

    if args.json:
        print(json.dumps({"lock_dir": base.as_posix(), "items": items}, ensure_ascii=False, indent=2))
    else:
        print(f"LOCK_DIR={base.as_posix()}")
        for it in items:
            held = it.get("held")
            held_str = "HELD" if held is True else ("FREE" if held is False else "N/A")
            extra = []
            if it.get("exists"):
                extra.append("exists")
            if "pid_alive" in it:
                extra.append(f"pid_alive={it['pid_alive']}")
            sfx = f" ({', '.join(extra)})" if extra else ""
            print(f"- {it['lock']}: {held_str}{sfx}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

