import argparse
import json
import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from tools.decision_bundle_registry import (
    DECISION_BUNDLE_ACTIONS_VERSION,
    DECISION_BUNDLE_SCHEMA_VERSION,
    DECISION_BUNDLE_SIGNALS_VERSION,
    REQUIRED_SIGNAL_KEYS,
    SIGNAL_CATEGORIES,
    SIGNAL_REGISTRY,
)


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


def _as_path(output_dir: Path, raw: str) -> Path:
    s = str(raw or "").strip()
    if not s:
        return Path("")
    p = Path(s)
    if p.is_absolute():
        return p
    return (output_dir / p).resolve()


def check_bundle(bundle: dict, *, output_dir: Path | None = None) -> list[str]:
    b = bundle if isinstance(bundle, dict) else {}
    errs: list[str] = []
    for k in ["schema", "schema_version", "signals_version", "actions_version", "ts_ms", "decision", "action", "reasons", "suggested_actions", "refs", "signals"]:
        if k not in b:
            errs.append(f"missing_key:{k}")
    if not isinstance(b.get("signals"), dict):
        errs.append("signals_not_dict")
    if not isinstance(b.get("refs"), dict):
        errs.append("refs_not_dict")
    if not isinstance(b.get("reasons"), list):
        errs.append("reasons_not_list")
    if not isinstance(b.get("suggested_actions"), list):
        errs.append("suggested_actions_not_list")

    decision = str(b.get("decision", "") or "").strip().upper()
    if decision and decision not in {"GO", "NO_GO", "FREEZE"}:
        errs.append(f"invalid_decision:{decision}")
    action = str(b.get("action", "") or "").strip().upper()
    if action and action not in {"CONTINUE", "HOLD", "BLOCK"}:
        errs.append(f"invalid_action:{action}")

    try:
        schema_ver = int(b.get("schema_version"))
        if schema_ver != int(DECISION_BUNDLE_SCHEMA_VERSION):
            errs.append(f"schema_version_mismatch:{schema_ver}")
    except Exception:
        errs.append("schema_version_invalid")
    try:
        signals_ver = int(b.get("signals_version"))
        if signals_ver != int(DECISION_BUNDLE_SIGNALS_VERSION):
            errs.append(f"signals_version_mismatch:{signals_ver}")
    except Exception:
        errs.append("signals_version_invalid")
    try:
        actions_ver = int(b.get("actions_version"))
        if actions_ver != int(DECISION_BUNDLE_ACTIONS_VERSION):
            errs.append(f"actions_version_mismatch:{actions_ver}")
    except Exception:
        errs.append("actions_version_invalid")

    for i, a in enumerate(b.get("suggested_actions") or []):
        if isinstance(a, dict):
            if not str(a.get("action", "") or "").strip():
                errs.append(f"suggested_actions[{i}].action_missing")
            if not str(a.get("reason", "") or "").strip():
                errs.append(f"suggested_actions[{i}].reason_missing")
            if "priority" in a:
                try:
                    int(a.get("priority"))
                except Exception:
                    errs.append(f"suggested_actions[{i}].priority_invalid")
            if "guardrails" in a and not isinstance(a.get("guardrails", {}), dict):
                errs.append(f"suggested_actions[{i}].guardrails_not_dict")
        elif isinstance(a, str):
            if not a.strip():
                errs.append(f"suggested_actions[{i}].empty")
        else:
            errs.append(f"suggested_actions[{i}].invalid_type:{type(a).__name__}")

    signals = b.get("signals") if isinstance(b.get("signals"), dict) else {}
    for name, sig in signals.items():
        if sig is None:
            continue
        if not isinstance(sig, dict):
            errs.append(f"signals[{name}].invalid_type:{type(sig).__name__}")
            continue
        for k in REQUIRED_SIGNAL_KEYS:
            if k not in sig:
                errs.append(f"signals[{name}].missing_key:{k}")
        blockers = sig.get("blockers", None)
        if blockers is not None and not isinstance(blockers, list):
            errs.append(f"signals[{name}].blockers_not_list")
        cat = sig.get("category", None)
        if cat is not None:
            c = str(cat or "").strip().upper()
            allowed = SIGNAL_CATEGORIES.get(str(name))
            if allowed is not None and c:
                if c in allowed:
                    pass
                elif any(str(x).endswith("=") and c.startswith(str(x)) for x in allowed):
                    pass
                else:
                    errs.append(f"signals[{name}].category_invalid:{c}")
        age = sig.get("age_sec", None)
        cap = sig.get("cap_age_sec", None)
        reg = SIGNAL_REGISTRY.get(str(name), {}) if isinstance(SIGNAL_REGISTRY.get(str(name), {}), dict) else {}
        freshness_required = bool(reg.get("freshness_required", False))
        last_ts = sig.get("last_ts_ms", None)
        if last_ts is None:
            last_ts = sig.get("exec_ts_ms", None)
        has_last_ts = last_ts is not None
        if freshness_required and has_last_ts and (age is None or cap is None):
            errs.append(f"signals[{name}].freshness_missing")
        if age is not None and cap is None:
            errs.append(f"signals[{name}].age_without_cap")
        if has_last_ts and cap is not None and age is None:
            errs.append(f"signals[{name}].cap_without_age")
        if age is not None:
            try:
                if int(age) < 0:
                    errs.append(f"signals[{name}].age_sec_negative")
            except Exception:
                errs.append(f"signals[{name}].age_sec_invalid")
        if cap is not None:
            try:
                if int(cap) < 0:
                    errs.append(f"signals[{name}].cap_age_sec_negative")
            except Exception:
                errs.append(f"signals[{name}].cap_age_sec_invalid")

    if output_dir is not None and output_dir.exists():
        refs = b.get("refs") if isinstance(b.get("refs"), dict) else {}
        for k, v in refs.items():
            if not isinstance(v, str):
                continue
            p = _as_path(output_dir, v)
            if not str(p):
                continue
            if not p.exists():
                errs.append(f"ref_missing:{k}={p.as_posix()}")
    return errs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--path", default="")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "") or "").strip()
    output_dir = Path(out_dir).resolve() if out_dir else None

    raw_path = str(args.path or "").strip()
    bundle_path = Path(raw_path).resolve() if raw_path else ((output_dir / "decision_bundle.json").resolve() if output_dir else Path(""))
    if not str(bundle_path) or not bundle_path.exists():
        print("DECISION_BUNDLE_CONTRACT SKIP (missing decision_bundle.json)")
        return 0

    bundle = _read_json(bundle_path)
    errs = check_bundle(bundle, output_dir=output_dir)
    if errs:
        print("DECISION_BUNDLE_CONTRACT FAIL")
        for e in errs[:80]:
            print(e)
        return 2
    print("DECISION_BUNDLE_CONTRACT OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
