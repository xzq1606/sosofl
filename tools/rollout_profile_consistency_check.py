from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(_read_text(path))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _expected_notional_from_profile(name: str) -> int | None:
    s = str(name or "").strip()
    m = re.fullmatch(r"rollout_(\d+)(k)?", s)
    if not m:
        return None
    n = int(m.group(1))
    if m.group(2):
        return int(n * 1000)
    return int(n)


def _to_int(x: object) -> int | None:
    try:
        return int(float(x))
    except Exception:
        return None


def _is_rollout_profile(name: str) -> bool:
    return bool(re.fullmatch(r"rollout_(\d+)(k)?", str(name or "").strip()))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--profiles", default="")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    out_dir = Path(args.output_dir).resolve() if str(args.output_dir or "").strip() else None
    ladder = _read_json(root / "configs" / "phase_e_rollout_ladder.json")
    profiles = ladder.get("profiles", []) if isinstance(ladder.get("profiles", []), list) else []
    if str(args.profiles or "").strip():
        profiles = [p.strip() for p in str(args.profiles).split(",") if p.strip()]

    items: list[dict] = []
    ok = True
    for p in profiles:
        name = str(p or "").strip()
        prof_path = root / "configs" / "profiles" / f"{name}.json"
        prof = _read_json(prof_path) if prof_path.exists() else {}
        env = prof.get("env", {}) if isinstance(prof.get("env", {}), dict) else {}
        exp = _expected_notional_from_profile(name)
        env_notional = _to_int(env.get("MAX_TOTAL_NOTIONAL", None))
        risk_path = str(env.get("RISK_POLICY_PATH", "") or "").strip()
        risk_full = (root / risk_path) if risk_path else Path("")
        risk = _read_json(risk_full) if risk_path and risk_full.exists() else {}
        risk_notional = _to_int(risk.get("max_total_notional", None))
        short_only = str(env.get("SHORT_ONLY_ENFORCE", "") or "").strip()

        errs: list[str] = []
        if not prof_path.exists():
            errs.append("missing_profile")
        if exp is not None and env_notional != exp:
            errs.append(f"max_total_notional_env={env_notional} expected={exp}")
        if not risk_path:
            errs.append("missing_risk_policy_path")
        if risk_path and not risk_full.exists():
            errs.append(f"missing_risk_policy_file={risk_path}")
        if risk_notional is not None and env_notional is not None and int(risk_notional) != int(env_notional):
            errs.append(f"max_total_notional_risk_policy={risk_notional} env={env_notional}")
        if _is_rollout_profile(name) and short_only != "1":
            errs.append(f"short_only_enforce={short_only or '(missing)'} expected=1")

        item_ok = len(errs) == 0
        ok = ok and item_ok
        items.append(
            {
                "profile": name,
                "ok": bool(item_ok),
                "errors": errs,
                "profile_path": prof_path.as_posix(),
                "risk_policy_path": risk_full.as_posix() if risk_path else None,
                "expected_notional": exp,
                "env_max_total_notional": env_notional,
                "risk_policy_max_total_notional": risk_notional,
                "env_short_only_enforce": short_only or None,
            }
        )

    report = {
        "ts_ms": int(time.time() * 1000),
        "ok": bool(ok),
        "items": items,
    }

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "rollout_profile_consistency_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": bool(ok), "profiles": len(items)}, ensure_ascii=False))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
