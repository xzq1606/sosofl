import argparse
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass


@dataclass
class ProbeResult:
    url: str
    attempts: int
    successes: int
    failures: int
    p50_ms: float | None
    p95_ms: float | None
    max_consecutive_failures: int
    max_consecutive_failure_sec: float
    samples_ms: list[float]
    errors_top: list[tuple[str, int]]


def _percentile(vals: list[float], q: float) -> float | None:
    if not vals:
        return None
    xs = sorted(vals)
    q = float(q)
    q = max(0.0, min(100.0, q))
    if len(xs) == 1:
        return float(xs[0])
    k = (len(xs) - 1) * (q / 100.0)
    f = int(k)
    c = min(len(xs) - 1, f + 1)
    if f == c:
        return float(xs[f])
    d0 = xs[f] * (c - k)
    d1 = xs[c] * (k - f)
    return float(d0 + d1)


def _make_opener(use_env_proxy: bool) -> urllib.request.OpenerDirector:
    if use_env_proxy:
        return urllib.request.build_opener(urllib.request.ProxyHandler())
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def probe_http_get(
    url: str,
    attempts: int = 60,
    interval_sec: float = 1.0,
    timeout_sec: float = 5.0,
    use_env_proxy: bool = True,
    user_agent: str = "quant-sosofl-net-probe/1.0",
) -> ProbeResult:
    opener = _make_opener(use_env_proxy=use_env_proxy)
    samples_ms: list[float] = []
    errors: dict[str, int] = {}
    successes = 0
    failures = 0

    max_consecutive_failures = 0
    max_consecutive_failure_sec = 0.0
    consecutive_failures = 0
    consecutive_fail_start = 0.0

    for i in range(int(attempts)):
        t0 = time.perf_counter()
        req = urllib.request.Request(url, headers={"User-Agent": user_agent})
        ok = False
        err_name = ""
        try:
            with opener.open(req, timeout=float(timeout_sec)) as resp:
                code = getattr(resp, "status", None)
                if code is None:
                    code = getattr(resp, "code", None)
                if code is None:
                    code = 0
                if int(code) >= 200 and int(code) < 300:
                    _ = resp.read(1024)
                    ok = True
                else:
                    err_name = f"HTTP_{int(code)}"
        except urllib.error.HTTPError as e:
            err_name = f"HTTP_{int(getattr(e, 'code', 0) or 0)}"
        except Exception as e:
            err_name = type(e).__name__

        dt_ms = (time.perf_counter() - t0) * 1000.0
        if ok:
            successes += 1
            samples_ms.append(float(dt_ms))
            if consecutive_failures > 0:
                dur = max(0.0, time.perf_counter() - consecutive_fail_start)
                max_consecutive_failures = max(max_consecutive_failures, consecutive_failures)
                max_consecutive_failure_sec = max(max_consecutive_failure_sec, dur)
                consecutive_failures = 0
                consecutive_fail_start = 0.0
        else:
            failures += 1
            errors[err_name or "UNKNOWN"] = errors.get(err_name or "UNKNOWN", 0) + 1
            if consecutive_failures == 0:
                consecutive_fail_start = time.perf_counter()
            consecutive_failures += 1

        if i < int(attempts) - 1 and interval_sec > 0:
            spent = time.perf_counter() - t0
            sleep = max(0.0, float(interval_sec) - spent)
            if sleep > 0:
                time.sleep(sleep)

    if consecutive_failures > 0:
        dur = max(0.0, time.perf_counter() - consecutive_fail_start)
        max_consecutive_failures = max(max_consecutive_failures, consecutive_failures)
        max_consecutive_failure_sec = max(max_consecutive_failure_sec, dur)

    errors_top = sorted(errors.items(), key=lambda x: (-x[1], x[0]))[:10]
    return ProbeResult(
        url=str(url),
        attempts=int(attempts),
        successes=int(successes),
        failures=int(failures),
        p50_ms=_percentile(samples_ms, 50),
        p95_ms=_percentile(samples_ms, 95),
        max_consecutive_failures=int(max_consecutive_failures),
        max_consecutive_failure_sec=float(round(max_consecutive_failure_sec, 3)),
        samples_ms=samples_ms[:],
        errors_top=errors_top,
    )


def to_dict(r: ProbeResult) -> dict:
    return {
        "url": r.url,
        "attempts": r.attempts,
        "successes": r.successes,
        "failures": r.failures,
        "success_rate": (float(r.successes) / float(r.attempts)) if r.attempts > 0 else 0.0,
        "latency_ms": {"p50": r.p50_ms, "p95": r.p95_ms},
        "max_consecutive_failures": r.max_consecutive_failures,
        "max_consecutive_failure_sec": r.max_consecutive_failure_sec,
        "errors_top": [{"error": k, "count": v} for k, v in r.errors_top],
        "env_proxy": {k: os.environ.get(k) for k in ["HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"] if os.environ.get(k)},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://api.binance.com/api/v3/time")
    ap.add_argument("--attempts", type=int, default=60)
    ap.add_argument("--interval-sec", type=float, default=1.0)
    ap.add_argument("--timeout-sec", type=float, default=5.0)
    ap.add_argument("--no-env-proxy", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    r = probe_http_get(
        url=str(args.url),
        attempts=int(args.attempts),
        interval_sec=float(args.interval_sec),
        timeout_sec=float(args.timeout_sec),
        use_env_proxy=not bool(args.no_env_proxy),
    )
    obj = to_dict(r)
    if args.json:
        print(json.dumps(obj, ensure_ascii=False))
    else:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    if obj["success_rate"] < 0.5:
        raise SystemExit("NET_PROBE LOW_SUCCESS_RATE")


if __name__ == "__main__":
    main()

