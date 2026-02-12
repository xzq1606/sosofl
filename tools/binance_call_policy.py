import json
import os
import time
from pathlib import Path
from typing import Any, Callable

from tools.binance_error_classify import ErrorClass, classify_error

_breaker: dict[str, dict] = {}


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _to_int(x: str | int | float | None, default: int) -> int:
    try:
        return int(float(x))  # type: ignore[arg-type]
    except Exception:
        return default


def _append_jsonl(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def call_with_policy(
    *,
    name: str,
    fn: Callable[[], Any],
    output_dir: str,
    run_id: str | None,
    exec_mode: str,
    breaker_key: str | None = None,
    max_retry: int | None = None,
) -> tuple[bool, Any, ErrorClass | None]:
    key = str(breaker_key or name)
    now_ms = _utc_ms()

    open_until = _to_int(_breaker.get(key, {}).get("open_until_ms", 0), 0)
    if open_until and now_ms < open_until:
        cls = ErrorClass("CIRCUIT_OPEN", "熔断中", False, "ONLY_REDUCE")
        _append_jsonl(
            Path(output_dir) / "executor_events.jsonl",
            {
                "ts_ms": now_ms,
                "run_id": run_id,
                "mode": exec_mode,
                "kind": "BINANCE_CALL_BLOCKED",
                "name": name,
                "breaker_key": key,
                "class": {"category": cls.category, "hint": cls.hint, "recommended_risk_mode": cls.recommended_risk_mode},
            },
        )
        return False, "CIRCUIT_OPEN", cls

    retry_n = max_retry
    if retry_n is None:
        retry_n = _to_int(os.environ.get("BINANCE_CALL_MAX_RETRY", 2), 2)

    last_err = ""
    last_cls: ErrorClass | None = None
    for attempt in range(int(retry_n) + 1):
        try:
            res = fn()
            st = _breaker.get(key, {})
            st["consecutive_failures"] = 0
            st.pop("open_until_ms", None)
            _breaker[key] = st
            return True, res, None
        except Exception as e:
            last_err = str(e)
            last_cls = classify_error(last_err)
            _append_jsonl(
                Path(output_dir) / "executor_events.jsonl",
                {
                    "ts_ms": _utc_ms(),
                    "run_id": run_id,
                    "mode": exec_mode,
                    "kind": "BINANCE_CALL_FAILED",
                    "name": name,
                    "breaker_key": key,
                    "attempt": attempt + 1,
                    "max_attempt": int(retry_n) + 1,
                    "error": last_err,
                    "class": {
                        "category": last_cls.category,
                        "hint": last_cls.hint,
                        "is_retryable": bool(last_cls.is_retryable),
                        "recommended_risk_mode": last_cls.recommended_risk_mode,
                    },
                },
            )
            if (not last_cls.is_retryable) or attempt >= int(retry_n):
                break
            base = 0.5 * (attempt + 1)
            cat = str(last_cls.category or "").upper()
            if cat in {"RATE_LIMIT", "IP_BAN"}:
                base = 1.5 * (attempt + 1)
            elif cat in {"SYSTEM_THROTTLED", "SERVICE_UNAVAILABLE", "EXECUTION_UNKNOWN"}:
                base = 0.8 * (attempt + 1)
            elif cat in {"NETWORK_TIMEOUT", "NETWORK_DNS", "NETWORK_CONNECTION"}:
                base = 0.7 * (attempt + 1)
            time.sleep(float(base))

    if last_cls and last_cls.category == "ORDER_NOT_EXIST":
        return False, last_err, last_cls

    fails_to_open = _to_int(os.environ.get("BINANCE_BREAKER_FAILS", 5), 5)
    open_sec = _to_int(os.environ.get("BINANCE_BREAKER_OPEN_SEC", 60), 60)
    st = _breaker.get(key, {})
    st["consecutive_failures"] = _to_int(st.get("consecutive_failures", 0), 0) + 1
    if st["consecutive_failures"] >= int(fails_to_open):
        st["open_until_ms"] = _utc_ms() + int(open_sec) * 1000
    _breaker[key] = st
    return False, last_err, last_cls
