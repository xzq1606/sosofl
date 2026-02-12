import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _parse_env_file(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _run(cmd: list[str], cwd: Path | None = None, timeout_sec: int = 30) -> dict:
    try:
        p = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout_sec,
            text=True,
        )
        return {"cmd": cmd, "rc": int(p.returncode), "out": str(p.stdout or "")}
    except subprocess.TimeoutExpired:
        return {"cmd": cmd, "rc": 124, "out": "TimeoutExpired"}
    except Exception as e:
        return {"cmd": cmd, "rc": 2, "out": f"{type(e).__name__}: {e}"}


def _write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text or "", encoding="utf-8", errors="ignore")


def _zip_dir(src_dir: Path, zip_path: Path) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(zip_path, "w", compression=ZIP_DEFLATED) as zf:
        for p in src_dir.rglob("*"):
            if p.is_dir():
                continue
            arc = p.relative_to(src_dir).as_posix()
            zf.write(p, arcname=arc)


def _default_output_dir(env_effective: dict[str, str]) -> Path:
    output_dir = str(env_effective.get("OUTPUT_DIR", "") or "").strip()
    if output_dir:
        return Path(output_dir)
    try:
        from tools.runtime_env import get_output_dir

        p = str(get_output_dir() or "").strip()
        if p:
            return Path(p).resolve()
    except Exception:
        pass
    return (Path.cwd() / "output").resolve()


def _run_python_module(module: str, args: list[str], repo_dir: Path, timeout_sec: int) -> dict:
    cmd = [sys.executable, "-m", module] + args
    return _run(cmd, cwd=repo_dir, timeout_sec=timeout_sec)


def _collect_linux_systemd(repo_dir: Path) -> dict:
    data: dict[str, object] = {}
    data["systemctl_status_supervisor"] = _run(
        ["systemctl", "status", "--no-pager", "quant-sosofl-supervisor.service"], cwd=repo_dir, timeout_sec=10
    )
    data["systemctl_list_timers"] = _run(["systemctl", "list-timers", "--all"], cwd=repo_dir, timeout_sec=10)
    data["journal_supervisor_tail"] = _run(
        ["journalctl", "-u", "quant-sosofl-supervisor.service", "-n", "400", "--no-pager"], cwd=repo_dir, timeout_sec=15
    )
    data["df_h"] = _run(["df", "-h"], cwd=repo_dir, timeout_sec=10)
    data["timedatectl"] = _run(["timedatectl"], cwd=repo_dir, timeout_sec=10)
    for cmd in [["chronyc", "tracking"], ["chronyc", "sources"], ["ntpq", "-p"]]:
        rc = _run(cmd, cwd=repo_dir, timeout_sec=10)
        key = "time_sync_" + "_".join(cmd)
        data[key] = rc
    return data


def _collect_windows_ops(repo_dir: Path) -> dict:
    data: dict[str, object] = {}
    ps = str(
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32"
        / "WindowsPowerShell"
        / "v1.0"
        / "powershell.exe"
    )
    data["scheduled_tasks_quant"] = _run(
        [
            ps,
            "-NoProfile",
            "-Command",
            "Get-ScheduledTask | ? { $_.TaskName -match 'quant|sosofl|autorun|watchdog|soak' } | "
            "Select-Object TaskName,State | Format-Table -AutoSize | Out-String -Width 4096",
        ],
        cwd=repo_dir,
        timeout_sec=20,
    )
    data["python_processes"] = _run(
        [
            ps,
            "-NoProfile",
            "-Command",
            "Get-Process python -ErrorAction SilentlyContinue | "
            "Select-Object Id,ProcessName,StartTime,CPU,Path | Format-Table -AutoSize | Out-String -Width 4096",
        ],
        cwd=repo_dir,
        timeout_sec=20,
    )
    data["disk"] = _run(
        [
            ps,
            "-NoProfile",
            "-Command",
            "Get-PSDrive -PSProvider FileSystem | Select-Object Name,Used,Free,Root | "
            "Format-Table -AutoSize | Out-String -Width 4096",
        ],
        cwd=repo_dir,
        timeout_sec=20,
    )
    return data


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--env-file", default="/etc/quant-sosofl/env")
    p.add_argument("--repo-dir", default=".")
    p.add_argument("--profile", default="smoke")
    p.add_argument("--include-qa-check", action="store_true")
    p.add_argument("--include-fast-gate-quick", action="store_true")
    p.add_argument("--include-production-gate", action="store_true")
    p.add_argument("--include-daily-status", action="store_true")
    p.add_argument("--include-system-logs", action="store_true")
    p.add_argument("--out-dir", default="")
    args = p.parse_args(argv)

    ts_ms = int(time.time() * 1000)
    repo_dir = Path(args.repo_dir).resolve()
    env_file = Path(args.env_file)

    env_from_file: dict[str, str] = {}
    if env_file.exists():
        env_from_file = _parse_env_file(_read_text(env_file))
    env_effective = dict(os.environ)
    env_effective.update({k: v for k, v in env_from_file.items() if v is not None})

    output_dir = _default_output_dir(env_effective)
    if args.out_dir:
        base_dir = Path(args.out_dir).resolve()
    else:
        base_dir = output_dir / "server_audit"
    audit_dir = base_dir / f"audit_{time.strftime('%Y%m%d_%H%M%S')}_{ts_ms}"
    audit_dir.mkdir(parents=True, exist_ok=True)

    meta = {
        "ts_ms": ts_ms,
        "repo_dir": repo_dir.as_posix(),
        "env_file": env_file.as_posix(),
        "output_dir": output_dir.as_posix(),
        "audit_dir": audit_dir.as_posix(),
        "platform": {"os_name": os.name, "sys_platform": sys.platform},
    }
    _write_json(audit_dir / "meta.json", meta)

    snap = _run_python_module(
        "tools.ops_snapshot",
        ["--env-file", str(env_file), "--repo-dir", str(repo_dir), "--pretty"]
        + (["--run-qa-check"] if args.include_qa_check else [])
        + (["--run-production-gate"] if args.include_production_gate else []),
        repo_dir=repo_dir,
        timeout_sec=900,
    )
    _write_text(audit_dir / "ops_snapshot.json", snap["out"])

    if args.include_fast_gate_quick:
        fg = _run_python_module("tools.fast_gate", ["--quick", "--profile", args.profile], repo_dir=repo_dir, timeout_sec=3600)
        _write_text(audit_dir / "fast_gate_quick.txt", fg["out"])

    if args.include_production_gate:
        pg = _run_python_module("tools.production_gate", ["--profile", args.profile], repo_dir=repo_dir, timeout_sec=3600)
        _write_text(audit_dir / "production_gate.txt", pg["out"])

    if args.include_daily_status:
        ds = _run_python_module("tools.daily_status", [], repo_dir=repo_dir, timeout_sec=600)
        _write_text(audit_dir / "daily_status_run.txt", ds["out"])

    if args.include_system_logs:
        if os.name != "nt":
            sysinfo = _collect_linux_systemd(repo_dir)
        else:
            sysinfo = _collect_windows_ops(repo_dir)
        _write_json(audit_dir / "system_info.json", sysinfo)

    archive = audit_dir.with_suffix(".zip")
    try:
        _zip_dir(audit_dir, archive)
    except Exception:
        pass

    result = {"audit_dir": audit_dir.as_posix(), "archive": archive.as_posix() if archive.exists() else None}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
