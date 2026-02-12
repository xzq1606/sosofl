import json
import sys
from pathlib import Path


def _must_exist(p: str) -> Path:
    path = Path(p)
    if not path.exists():
        raise SystemExit(f"STEP_A_STATIC_CHECK FAIL: missing {p}")
    return path


def main() -> int:
    _must_exist("deploy/systemd/quant-sosofl-mainnet-daily-pipeline.service")
    _must_exist("deploy/systemd/quant-sosofl-mainnet-daily-pipeline.timer")
    _must_exist("deploy/systemd/README.md")
    _must_exist("docs/step_a_mainnet_dryrun_24h_sop.md")
    _must_exist("tools/step_a_preflight.py")
    cfg = _must_exist("configs/daily_pipeline_mainnet_rollout_0_dryrun.json")
    try:
        obj = json.loads(cfg.read_text(encoding="utf-8"))
    except Exception:
        raise SystemExit("STEP_A_STATIC_CHECK FAIL: invalid JSON configs/daily_pipeline_mainnet_rollout_0_dryrun.json")
    if not isinstance(obj, dict):
        raise SystemExit("STEP_A_STATIC_CHECK FAIL: pipeline config must be object")
    svc = _must_exist("deploy/systemd/quant-sosofl-mainnet-daily-pipeline.service")
    txt = svc.read_text(encoding="utf-8", errors="ignore")
    if "PIPELINE_CONFIG=" in txt:
        raise SystemExit("STEP_A_STATIC_CHECK FAIL: daily pipeline unit must not hardcode PIPELINE_CONFIG")
    print("STEP_A_STATIC_CHECK OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
