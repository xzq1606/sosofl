import argparse
import json
import os
import time
from pathlib import Path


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
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _get_run_id() -> str | None:
    try:
        from tools.acceptance_run_registry import get_current_run_id

        rid = get_current_run_id()
        rid = str(rid or "").strip()
        return rid or None
    except Exception:
        pass
    st = _load_json(_output_root() / "acceptance_state.json")
    if isinstance(st, dict):
        cur = str(st.get("current_run_id") or "").strip()
        ended = bool(st.get("ended", False))
        if cur and not ended:
            return cur
    return None


def main():
    if os.name == "nt":
        allow = str(os.environ.get("ALLOW_LOCAL_SOAK", "") or "").strip().upper() in {"1", "TRUE", "YES", "Y"}
        if not allow:
            raise SystemExit("Refusing to start M6 soak on Windows. Run on server or set ALLOW_LOCAL_SOAK=1.")

    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    args = ap.parse_args()

    out = _output_root()
    p = out / "m6_soak_start.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    run_id = _get_run_id()

    end_p = out / "m6_soak_end.json"
    cur = _load_json(p)
    same_run_started = (
        isinstance(cur, dict)
        and "ts_ms" in cur
        and str(cur.get("run_id") or "") == str(run_id or "")
    )
    if same_run_started and (not args.reset):
        try:
            if end_p.exists():
                end_p.unlink()
        except Exception:
            pass
        print(f"KEEP {p}")
        return

    payload = {"ts_ms": int(time.time() * 1000), "run_id": run_id}
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        if run_id:
            base = out / "acceptance_runs" / str(run_id)
            base.mkdir(parents=True, exist_ok=True)
            (base / "m6_soak_start.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    try:
        if end_p.exists():
            end_p.unlink()
    except Exception:
        pass
    print(f"WROTE {p}")


if __name__ == "__main__":
    main()
