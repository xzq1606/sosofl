import json
import os
from pathlib import Path


def _load_json(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def main():
    cfg = _load_json(Path("configs/m7_acceptance.json")) or {}
    policy_path = Path(str(os.environ.get("RISK_POLICY_PATH", "configs/risk_policy.json") or "configs/risk_policy.json").strip())
    policy = _load_json(policy_path)
    if not isinstance(policy, dict):
        raise SystemExit(f"M7 NO-GO: missing {policy_path.as_posix()}")

    rules = policy.get("rules", {}) if isinstance(policy.get("rules", {}), dict) else {}
    limits = policy.get("limits", {}) if isinstance(policy.get("limits", {}), dict) else {}

    required_rules = cfg.get("require_rules", [])
    if not isinstance(required_rules, list):
        required_rules = []
    missing_rules = [k for k in required_rules if k not in rules]
    if missing_rules:
        raise SystemExit(f"M7 NO-GO: missing rules keys: {missing_rules}")

    if bool(cfg.get("require_limits", True)):
        mp = int(cfg.get("min_max_positions_count", 1) or 1)
        mn = float(cfg.get("min_max_total_notional", 1) or 1)
        max_pos = int(limits.get("max_positions_count", 0) or 0)
        max_notional = float(limits.get("max_total_notional", 0) or 0)
        if max_pos < mp:
            raise SystemExit(f"M7 NO-GO: limits.max_positions_count={max_pos} need>={mp}")
        if max_notional < mn:
            raise SystemExit(f"M7 NO-GO: limits.max_total_notional={max_notional} need>={mn}")

    print("M7_RISK_POLICY PASS")


if __name__ == "__main__":
    main()
