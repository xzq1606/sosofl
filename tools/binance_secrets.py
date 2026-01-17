import json
import os
from pathlib import Path


def load_binance_key_secret() -> tuple[str, str]:
    key = os.environ.get("BINANCE_API_KEY", "") or os.environ.get("BINANCE_KEY", "")
    secret = os.environ.get("BINANCE_API_SECRET", "") or os.environ.get("BINANCE_SECRET", "")
    if key and secret:
        return key, secret

    file_env = str(os.environ.get("BINANCE_SECRETS_FILE", "") or "").strip()
    cands = []
    if file_env:
        cands.append(Path(file_env))
    cands.append(Path("secrets") / "binance.json")

    for p in cands:
        if not p.exists():
            continue
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        k = str(obj.get("BINANCE_API_KEY") or obj.get("api_key") or obj.get("key") or "").strip()
        s = str(obj.get("BINANCE_API_SECRET") or obj.get("api_secret") or obj.get("secret") or "").strip()
        if k and s:
            return k, s

    raise SystemExit("Missing BINANCE_API_KEY/BINANCE_API_SECRET (env) or secrets/binance.json (file)")

