import argparse
import json
import re
import sys
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _parse_systemd_duration_to_seconds(s: str) -> int | None:
    raw = str(s or "").strip()
    if not raw:
        return None
    total = 0.0
    seen = False
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*([a-zA-Z]+)?", raw):
        val_s = m.group(1)
        unit = (m.group(2) or "s").strip().lower()
        if not val_s:
            continue
        v = float(val_s)
        if unit in {"s", "sec", "second", "seconds"}:
            total += v
        elif unit in {"m", "min", "minute", "minutes"}:
            total += v * 60.0
        elif unit in {"h", "hr", "hour", "hours"}:
            total += v * 3600.0
        elif unit in {"d", "day", "days"}:
            total += v * 86400.0
        else:
            return None
        seen = True
    if not seen:
        return None
    return int(total)


def _read_timer_interval_sec(timer_path: Path) -> dict:
    txt = timer_path.read_text(encoding="utf-8", errors="replace")
    on_unit = ""
    for ln in txt.splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("OnUnitActiveSec="):
            on_unit = s.split("=", 1)[1].strip()
            break
    sec = _parse_systemd_duration_to_seconds(on_unit)
    return {"path": timer_path.as_posix(), "OnUnitActiveSec": on_unit or None, "interval_sec": sec}


def _find_contract(contracts: list[dict], name: str) -> dict | None:
    nm = str(name or "").strip()
    if not nm:
        return None
    for c in contracts:
        if str(c.get("name", "") or "").strip() == nm:
            return c
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contracts", default="configs/phase_e_artifact_contracts.json")
    ap.add_argument("--timer", default="deploy/systemd/quant-sosofl-phasee-pipeline-controller.timer")
    ap.add_argument("--names", default="pipeline_report,decision_bundle")
    args = ap.parse_args(argv)

    contracts_path = (_REPO_ROOT / str(args.contracts)).resolve()
    timer_path = (_REPO_ROOT / str(args.timer)).resolve()

    cfg = _read_json(contracts_path)
    contracts = cfg.get("contracts", [])
    contracts = contracts if isinstance(contracts, list) else []

    timer = _read_timer_interval_sec(timer_path)
    interval_sec = timer.get("interval_sec", None)

    names = [x.strip() for x in str(args.names).split(",") if x.strip()]
    checks: list[dict] = []
    failed: list[str] = []

    if interval_sec is None:
        failed.append("timer_interval_parse_failed")
    for nm in names:
        c = _find_contract(contracts, nm)
        if not isinstance(c, dict):
            failed.append(f"missing_contract:{nm}")
            continue
        max_age = c.get("max_age_sec", None)
        max_age = int(max_age) if isinstance(max_age, (int, float)) else None
        ok = bool(interval_sec is not None and max_age is not None and interval_sec <= max_age)
        if not ok:
            failed.append(f"interval_gt_max_age:{nm}")
        checks.append({"name": nm, "max_age_sec": max_age, "ok": ok})

    payload = {
        "ok": bool(not failed),
        "contracts_path": contracts_path.as_posix(),
        "timer": timer,
        "checks": checks,
        "failed": failed,
    }
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return 0 if payload["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
