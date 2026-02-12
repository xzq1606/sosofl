import json
import os
import subprocess
import sys
import time
from pathlib import Path
import shutil

try:
    from tools.runtime_env import get_repo_root

    root = get_repo_root()
except Exception:
    root = Path(__file__).resolve().parents[1]

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")


def _load_json(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _load_profile(name: str) -> dict:
    try:
        from tools.runtime_env import load_profile

        return load_profile(name)
    except Exception:
        return {}


def _tail_jsonl(path: Path, max_lines: int = 20000):
    if not path.exists():
        return []
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            if size <= 0:
                return []
            buf = b""
            pos = size
            lines: list[bytes] = []
            while pos > 0 and len(lines) <= max_lines:
                read_size = min(64 * 1024, pos)
                pos -= read_size
                f.seek(pos, 0)
                chunk = f.read(read_size)
                buf = chunk + buf
                parts = buf.split(b"\n")
                buf = parts[0]
                tail = parts[1:]
                for b in reversed(tail):
                    if b.strip():
                        lines.append(b)
                    if len(lines) >= max_lines:
                        break
            lines = list(reversed(lines[:max_lines]))
    except Exception:
        return []
    out = []
    for b in lines:
        try:
            ln = b.decode("utf-8", errors="ignore")
            out.append(json.loads(ln))
        except Exception:
            continue
    return out


def _tail_text(path: Path, max_lines: int = 2000) -> str:
    if not path.exists():
        return ""
    try:
        bs = _tail_jsonl(path, max_lines=max_lines)
        if bs and isinstance(bs[0], dict):
            return "\n".join(json.dumps(x, ensure_ascii=False) for x in bs).strip()
    except Exception:
        pass
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            size = f.tell()
            if size <= 0:
                return ""
            buf = b""
            pos = size
            lines: list[bytes] = []
            while pos > 0 and len(lines) <= max_lines:
                read_size = min(64 * 1024, pos)
                pos -= read_size
                f.seek(pos, 0)
                chunk = f.read(read_size)
                buf = chunk + buf
                parts = buf.split(b"\n")
                buf = parts[0]
                tail = parts[1:]
                for b in reversed(tail):
                    if b.strip():
                        lines.append(b)
                    if len(lines) >= max_lines:
                        break
            lines = list(reversed(lines[:max_lines]))
        return "\n".join(x.decode("utf-8", errors="ignore") for x in lines).strip()
    except Exception:
        return ""


def _write_incident_bundle(kind: str, cfg_path: str, st: dict, note: str | None = None):
    ts = int(time.time())
    base = _output_root() / "incidents" / f"{ts}_{kind}"
    base.mkdir(parents=True, exist_ok=True)

    try:
        src_cfg = Path(cfg_path)
        if src_cfg.exists():
            (base / src_cfg.name).write_text(src_cfg.read_text(encoding="utf-8"), encoding="utf-8")
    except Exception:
        pass

    out_root = _output_root()
    for p in ["m6_soak_start.json", "m6_soak_end.json", "m6_auto_verify.json"]:
        try:
            src = out_root / p
            if src.exists():
                (base / src.name).write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        except Exception:
            pass

    for p in [
        "live_pnl_snapshot.jsonl",
        "reconciliation_report.jsonl",
        "risk_events.jsonl",
        "executor_events.jsonl",
        "healthcheck.json",
    ]:
        try:
            src = out_root / p
            if src.exists():
                (base / src.name).write_text(_tail_text(src), encoding="utf-8")
        except Exception:
            pass

    payload = {
        "ts_ms": int(time.time() * 1000),
        "run_id": None,
        "kind": kind,
        "note": note,
        "cfg_path": cfg_path,
        "status": "OK" if bool(st.get("ok")) else "ERROR",
        "pct100": st.get("pct100"),
        "remain_ms": st.get("remain_ms"),
        "max_gap_ms": st.get("max_gap_ms"),
        "last_age_ms": st.get("last_age_ms"),
        "last_recon_severity": st.get("last_recon_severity"),
        "only_reduce_events": st.get("only_reduce_events"),
        "halt_events": st.get("halt_events"),
        "reasons": st.get("reasons"),
    }
    try:
        from tools.acceptance_run_registry import get_current_run_id

        payload["run_id"] = get_current_run_id()
    except Exception:
        payload["run_id"] = None
    try:
        (base / "summary.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    rid = str(payload.get("run_id") or "").strip()
    if rid:
        try:
            dst = _output_root() / "acceptance_runs" / rid / "incidents" / base.name
            dst.mkdir(parents=True, exist_ok=True)
            for p in base.iterdir():
                if p.is_file():
                    shutil.copy2(p, dst / p.name)
        except Exception:
            pass
        try:
            from tools.acceptance_run_registry import append_event

            append_event(
                "m6_incident_bundle",
                note=str(kind),
                status=payload.get("status"),
                incident_dir=base.as_posix(),
                archived_dir=str(dst.as_posix()) if "dst" in locals() else None,
                reasons=payload.get("reasons"),
            )
        except Exception:
            pass
    try:
        out_root.mkdir(parents=True, exist_ok=True)
        with (out_root / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass
    _run_notifier()


def _append_alert(kind: str, cfg_path: str, st: dict, note: str | None = None, status: str | None = None):
    payload = {
        "ts_ms": int(time.time() * 1000),
        "run_id": None,
        "kind": kind,
        "note": note,
        "cfg_path": cfg_path,
        "status": status,
        "pct100": st.get("pct100"),
        "remain_ms": st.get("remain_ms"),
        "max_gap_ms": st.get("max_gap_ms"),
        "last_age_ms": st.get("last_age_ms"),
        "last_recon_severity": st.get("last_recon_severity"),
        "only_reduce_events": st.get("only_reduce_events"),
        "halt_events": st.get("halt_events"),
        "reasons": st.get("reasons"),
        "last_snapshot_ts": st.get("last_snapshot_ts"),
    }
    try:
        from tools.acceptance_run_registry import get_current_run_id

        payload["run_id"] = get_current_run_id()
    except Exception:
        payload["run_id"] = None
    try:
        out_root = _output_root()
        out_root.mkdir(parents=True, exist_ok=True)
        with (out_root / "alerts.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        pass
    try:
        from tools.acceptance_run_registry import append_event

        append_event(kind, note=note, status=status, **{k: v for k, v in payload.items() if k not in {"ts_ms", "run_id", "kind", "note", "status"}})
    except Exception:
        pass
    _run_notifier()


def _run_notifier():
    try:
        subprocess.run([sys.executable, str(root / "tools" / "telegram_notifier.py"), "--once"], cwd=str(Path.cwd()), timeout=20)
    except Exception:
        pass


def _fmt_hms(ms: int) -> str:
    if ms <= 0:
        return "0s"
    s = int(ms // 1000)
    h = s // 3600
    m = (s % 3600) // 60
    sec = s % 60
    if h > 0:
        return f"{h}h{m:02d}m"
    if m > 0:
        return f"{m}m{sec:02d}s"
    return f"{sec}s"

def _render_bar(pct100: float, width: int = 20, filled: str = "█", empty: str = "░") -> str:
    pct = max(0.0, min(100.0, pct100))
    n = int((pct / 100.0) * width)
    n = max(0, min(width, n))
    return f"[{filled * n}{empty * (width - n)}]"


def _compute_progress(cfg_path: str):
    cfg = _load_json(Path(cfg_path)) or {}
    window_hours = float(cfg.get("window_hours", 6) or 6)
    min_hours_covered = float(cfg.get("min_hours_covered", 3) or 3)
    max_gap_sec = float(cfg.get("max_snapshot_gap_sec", 180) or 180)
    require_recon = set([str(x).upper() for x in (cfg.get("require_recon_severity", ["OK"]) or [])])
    max_only_reduce = int(cfg.get("max_only_reduce_events", 5) or 5)
    disallow_halt = bool(cfg.get("disallow_halt", True))

    now_ms = int(time.time() * 1000)
    start_ms = now_ms - int(window_hours * 3600 * 1000)
    out_root = _output_root()
    start_marker = _load_json(out_root / "m6_soak_start.json")
    if isinstance(start_marker, dict) and "ts_ms" in start_marker:
        try:
            start_ms = max(start_ms, int(start_marker.get("ts_ms") or 0))
        except Exception:
            pass

    snaps = _tail_jsonl(out_root / "live_pnl_snapshot.jsonl")
    snaps = [s for s in snaps if isinstance(s, dict) and int(s.get("ts_ms", 0) or 0) >= start_ms]
    snaps.sort(key=lambda x: int(x.get("ts_ms", 0) or 0))

    ts_list = [int(s.get("ts_ms", 0) or 0) for s in snaps if int(s.get("ts_ms", 0) or 0) > 0]
    ts_list.sort()
    covered_ms = (ts_list[-1] - ts_list[0]) if len(ts_list) >= 2 else 0
    need_ms = int(min_hours_covered * 3600 * 1000)
    pct = (covered_ms / need_ms) if need_ms > 0 else 0.0
    pct100 = max(0.0, min(100.0, pct * 100.0))
    remain_ms = max(0, need_ms - covered_ms)

    gaps = []
    for a, b in zip(ts_list, ts_list[1:]):
        gaps.append(int(b) - int(a))
    max_gap_ms = max(gaps) if gaps else 0
    last_age_ms = (now_ms - int(ts_list[-1])) if ts_list else None

    recon = _tail_jsonl(out_root / "reconciliation_report.jsonl")
    recon = [r for r in recon if isinstance(r, dict) and int(r.get("ts_ms", 0) or 0) >= start_ms]
    last_recon = str(recon[-1].get("severity", "")).upper() if recon else None
    recon_ok = (last_recon in require_recon) if last_recon is not None else True

    risk = _tail_jsonl(out_root / "risk_events.jsonl")
    risk = [r for r in risk if isinstance(r, dict) and int(r.get("ts_ms", 0) or 0) >= start_ms]
    only_reduce = [r for r in risk if str(r.get("new_mode", "")).upper() == "ONLY_REDUCE"]
    halt = [r for r in risk if str(r.get("new_mode", "")).upper() == "HALT"]

    ok = True
    reasons = []
    if len(ts_list) < 2:
        ok = False
        reasons.append("insufficient_snapshots")
    if last_age_ms is not None and last_age_ms > int(max_gap_sec * 1000):
        ok = False
        reasons.append(f"snapshot_stale_ms={last_age_ms} cap_ms={int(max_gap_sec*1000)}")
    if max_gap_ms > int(max_gap_sec * 1000):
        ok = False
        reasons.append(f"max_gap_ms={max_gap_ms} cap_ms={int(max_gap_sec*1000)}")
    if not recon_ok:
        ok = False
        reasons.append(f"last_recon_severity={last_recon} allowed={sorted(require_recon)}")
    if len(only_reduce) > max_only_reduce:
        ok = False
        reasons.append(f"only_reduce_events={len(only_reduce)} cap={max_only_reduce}")
    if disallow_halt and halt:
        ok = False
        reasons.append("halt_events_present")

    marks = [20, 40, 60, 80, 100]
    next_mark = next((m for m in marks if pct100 < m), None)

    return {
        "cfg_path": cfg_path,
        "covered_ms": covered_ms,
        "need_ms": need_ms,
        "pct100": pct100,
        "remain_ms": remain_ms,
        "next_mark": next_mark,
        "max_gap_ms": max_gap_ms,
        "last_age_ms": last_age_ms,
        "last_snapshot_ts": ts_list[-1] if ts_list else None,
        "last_recon_severity": last_recon,
        "only_reduce_events": len(only_reduce),
        "halt_events": len(halt),
        "ok": ok,
        "reasons": reasons,
    }


def _run_verify(cfg_path: str, profile: str | None) -> bool:
    exe = sys.executable
    def _run(argv: list[str]) -> tuple[bool, str]:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return (p.returncode == 0), (p.stdout or "")

    ok1, out1 = _run([exe, str(root / "run_executor.py")])
    print("VERIFY run_executor:", "OK" if ok1 else "FAIL")
    if out1.strip():
        print(out1.strip())

    ok2, out2 = _run([exe, str(root / "tools" / "m6_soak_check.py"), cfg_path])
    print("VERIFY m6_soak_check:", "PASS" if ok2 else "FAIL")
    if out2.strip():
        print(out2.strip())

    argv_pg = [exe, str(root / "tools" / "production_gate.py"), "--m6-cfg", cfg_path]
    if profile:
        argv_pg += ["--profile", profile]
    ok3, out3 = _run(argv_pg)
    print("VERIFY production_gate:", "GO" if ok3 else "NO-GO")
    if out3.strip():
        print(out3.strip())

    try:
        out_root = _output_root()
        out_root.mkdir(parents=True, exist_ok=True)
        (out_root / "m6_auto_verify.json").write_text(
            json.dumps(
                {
                    "ts_ms": int(time.time() * 1000),
                    "cfg_path": cfg_path,
                    "profile": profile,
                    "run_executor_ok": ok1,
                    "m6_soak_check_ok": ok2,
                    "production_gate_ok": ok3,
                    "outputs": {
                        "run_executor": out1.strip(),
                        "m6_soak_check": out2.strip(),
                        "production_gate": out3.strip(),
                    },
                    "status": "PASS" if (ok1 and ok2 and ok3) else "FAIL",
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass

    return ok1 and ok2 and ok3


def main(argv: list[str] | None = None):
    argv = argv if argv is not None else sys.argv[1:]
    profile = None
    if "--profile" in argv:
        i = argv.index("--profile")
        if i + 1 < len(argv):
            profile = argv[i + 1]
    cfg_path = None
    interval_sec = None
    pos = [a for a in argv if a and not str(a).startswith("-")]
    if len(pos) >= 1:
        cfg_path = pos[0]
    if len(pos) >= 2:
        try:
            interval_sec = int(pos[1])
        except Exception:
            interval_sec = None
    if profile is None:
        profile = str(os.environ.get("ACCEPTANCE_PROFILE", "") or "").strip() or None
    if profile:
        prof = _load_profile(profile)
        if not cfg_path:
            cfg_path = str(prof.get("m6_cfg") or "").strip() or None
        if interval_sec is None:
            try:
                interval_sec = int(prof.get("watch_interval_sec") or 60)
            except Exception:
                interval_sec = None
    cfg_path = cfg_path or "configs/m6_acceptance.json"
    interval_sec = interval_sec if interval_sec is not None else 60
    auto_verify = True
    if "--no-verify" in argv:
        auto_verify = False
    fail_fast = True
    if "--no-fail-fast" in argv:
        fail_fast = False

    last_bucket = -1
    last_ok = None
    bad_streak = 0
    last_alert_ms = 0
    while True:
        st = _compute_progress(cfg_path)
        now_ms = int(time.time() * 1000)
        bucket = int(st["pct100"] // 20) * 20
        bucket = min(bucket, 100)
        ok = bool(st["ok"])

        should_print = False
        if bucket != last_bucket:
            last_bucket = bucket
            should_print = True
        if last_ok is None:
            last_ok = ok
            should_print = True
        if ok != last_ok:
            last_ok = ok
            should_print = True

        if should_print:
            status = "OK" if ok else "ERROR"
            _append_alert("m6_watch_progress", cfg_path, st, status=status)
            last_alert_ms = now_ms
            shown_pct = int(st["pct100"])
            if st["pct100"] < 100.0:
                shown_pct = max(0, min(99, shown_pct))
            else:
                shown_pct = 100
            print(
                "进度:",
                _render_bar(st["pct100"]),
                f"{shown_pct}%",
                f"(next={st['next_mark'] if st['next_mark'] is not None else 'DONE'})",
                f"remain={_fmt_hms(st['remain_ms'])}",
                status,
                (f"recon={st['last_recon_severity']} max_gap_ms={st['max_gap_ms']} last_age_ms={st['last_age_ms']} only_reduce={st['only_reduce_events']} halt={st['halt_events']} reasons={st['reasons']}" if not ok else ""),
            )

        if fail_fast:
            reasons = list(st.get("reasons") or [])
            if ok or reasons == ["insufficient_snapshots"]:
                bad_streak = 0
            else:
                bad_streak += 1
            if bad_streak >= 2:
                _write_incident_bundle("fail_fast", cfg_path, st, note="bad_streak>=2")
                raise SystemExit(2)

        if st["pct100"] >= 100.0:
            print("M6_WATCH DONE")
            _append_alert("m6_watch_done", cfg_path, st, status="OK" if ok else "ERROR")
            if auto_verify:
                if st.get("last_snapshot_ts"):
                    out_root = _output_root()
                    out_root.mkdir(parents=True, exist_ok=True)
                    (out_root / "m6_soak_end.json").write_text(
                        json.dumps({"ts_ms": int(st["last_snapshot_ts"])}, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                print("M6_WATCH AUTO_VERIFY START")
                ok_verify = _run_verify(cfg_path, profile)
                print("M6_WATCH AUTO_VERIFY", "PASS" if ok_verify else "FAIL")
                if not ok_verify:
                    _write_incident_bundle("auto_verify_fail", cfg_path, st, note="auto_verify_fail")
                    raise SystemExit(3)
                try:
                    from tools.acceptance_run_registry import get_current_run_id

                    rid = get_current_run_id()
                    run_dir = _output_root() / "acceptance_runs" / rid
                    run_dir.mkdir(parents=True, exist_ok=True)
                    for name in ["m6_soak_start.json", "m6_soak_end.json", "m6_auto_verify.json"]:
                        p = _output_root() / name
                        if p.exists():
                            shutil.copy2(p, run_dir / name)
                except Exception:
                    pass
            return
        if last_alert_ms <= 0 or (now_ms - last_alert_ms) >= max(30_000, int(interval_sec) * 1000):
            _append_alert("m6_watch_heartbeat", cfg_path, st, status="OK" if ok else "ERROR")
            last_alert_ms = now_ms
        sleep_sec = max(5, int(interval_sec))
        if st["remain_ms"] <= 30 * 60 * 1000:
            sleep_sec = min(sleep_sec, 60)
        if st["remain_ms"] <= 10 * 60 * 1000:
            sleep_sec = min(sleep_sec, 30)
        time.sleep(sleep_sec)


if __name__ == "__main__":
    main()
