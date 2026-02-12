from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def _read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(_read_text(path))
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _to_float(x: object, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


def _load_position_risk_from_fixture() -> list[dict] | None:
    s = str(os.environ.get("POSITION_RISK_FIXTURE_JSON", "") or "").strip()
    if not s:
        return None
    try:
        obj = json.loads(s)
    except Exception:
        return None
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    return None


def _load_position_risk_from_binance() -> tuple[list[dict] | None, str | None]:
    try:
        from binance.cm_futures import CMFutures
        from binance.um_futures import UMFutures
    except Exception as e:
        return None, f"binance_connector_import_failed:{e}"
    try:
        from tools.binance_secrets import load_binance_key_secret
    except Exception:
        try:
            from binance_secrets import load_binance_key_secret
        except Exception as e:
            return None, f"secrets_loader_import_failed:{e}"

    try:
        key, secret = load_binance_key_secret()
    except BaseException as e:
        return None, f"missing_or_invalid_secrets:{str(e)[:300]}"

    testnet = str(os.environ.get("BINANCE_TESTNET", "") or "").strip().lower() in {"1", "true", "yes", "y", "on"}
    base_url = (
        str(os.environ.get("BINANCE_TESTNET_BASE_URL", "https://testnet.binancefuture.com") or "").strip() or "https://testnet.binancefuture.com"
    ) if testnet else None
    flavor = str(os.environ.get("BINANCE_FUTURES_FLAVOR", "UM") or "UM").strip().upper()
    is_cm = flavor in {"CM", "COIN", "COINM", "COIN-M"}
    cls = CMFutures if is_cm else UMFutures
    try:
        cli = cls(key=key, secret=secret, base_url=base_url) if base_url else cls(key=key, secret=secret)
        pos = cli.get_position_risk()
    except BaseException as e:
        return None, f"position_risk_fetch_failed:{str(e)[:300]}"
    if isinstance(pos, list):
        return [x for x in pos if isinstance(x, dict)], None
    return None, "position_risk_non_list_response"


def _liq_distance_bps(p: dict) -> float | None:
    amt = _to_float(p.get("positionAmt", None), None)
    if amt is None or abs(float(amt)) <= 0:
        return None
    mark = _to_float(p.get("markPrice", None), None)
    liq = _to_float(p.get("liquidationPrice", None), None)
    if mark is None or mark <= 0 or liq is None or liq <= 0:
        return None
    if float(amt) > 0:
        return float((float(mark) - float(liq)) / float(mark) * 10000.0)
    return float((float(liq) - float(mark)) / float(mark) * 10000.0)


def build_report(output_dir: str, cfg_path: str) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    mode = str(cfg.get("mode", "observe") or "observe").strip().lower() or "observe"
    thresholds = cfg.get("thresholds", {}) if isinstance(cfg.get("thresholds", {}), dict) else {}
    actions_cfg = cfg.get("actions", {}) if isinstance(cfg.get("actions", {}), dict) else {}

    warn_bps = float(thresholds.get("min_liquidation_distance_bps_warn", 200.0) or 200.0)
    critical_bps = float(thresholds.get("min_liquidation_distance_bps_critical", 100.0) or 100.0)
    if critical_bps > warn_bps:
        critical_bps = warn_bps

    pos = _load_position_risk_from_fixture()
    source = "fixture"
    err = None
    if pos is None:
        pos, err = _load_position_risk_from_binance()
        source = "binance"
    pos = pos or []

    per_symbol = []
    min_dist = None
    below_warn = 0
    below_critical = 0
    for p in pos:
        if not isinstance(p, dict):
            continue
        sym = str(p.get("symbol", "") or "").strip().upper()
        amt = _to_float(p.get("positionAmt", None), None)
        if amt is None or abs(float(amt)) <= 0:
            continue
        dist = _liq_distance_bps(p)
        if dist is not None:
            min_dist = dist if min_dist is None else min(float(min_dist), float(dist))
            if float(dist) < float(warn_bps):
                below_warn += 1
            if float(dist) < float(critical_bps):
                below_critical += 1
        per_symbol.append(
            {
                "symbol": sym or None,
                "positionAmt": float(amt),
                "notional": _to_float(p.get("notional", None), None),
                "markPrice": _to_float(p.get("markPrice", None), None),
                "liquidationPrice": _to_float(p.get("liquidationPrice", None), None),
                "liq_distance_bps": float(dist) if dist is not None else None,
                "leverage": _to_float(p.get("leverage", None), None),
                "marginType": p.get("marginType", None),
            }
        )
    per_symbol.sort(key=lambda x: float(x.get("liq_distance_bps", 1e18) or 1e18))

    reasons: list[str] = []
    warnings: list[str] = []
    ok_data = bool(per_symbol) and (min_dist is not None)
    if not ok_data:
        warnings.append("missing_liquidation_distance_data")
        if err:
            warnings.append(str(err)[:160])

    if min_dist is not None and float(min_dist) < float(critical_bps):
        reasons.append(f"min_liquidation_distance_bps={float(min_dist):.4f} < {float(critical_bps):.4f}")
    elif min_dist is not None and float(min_dist) < float(warn_bps):
        warnings.append(f"min_liquidation_distance_bps={float(min_dist):.4f} < {float(warn_bps):.4f}")

    status = "PASS"
    if reasons:
        status = "FAIL"
    elif warnings:
        status = "WARN"

    suggested_actions: list[dict] = []
    warn_action = str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
    fail_action = str(actions_cfg.get("fail_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
    if status == "FAIL":
        suggested_actions.append({"action": fail_action, "reason": "position_risk_fail"})
        suggested_actions.append({"action": "REDUCE_POSITION_SIZE", "reason": "liquidation_distance_critical"})
        suggested_actions.append({"action": "ONLY_REDUCE", "reason": "liquidation_distance_critical"})
    if status == "WARN":
        suggested_actions.append({"action": warn_action, "reason": "position_risk_warn"})

    if mode == "observe" and status == "FAIL":
        status = "WARN"

    return {
        "schema": "position_risk_report_v1",
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "mode": mode,
        "source": source,
        "ok_data": bool(ok_data),
        "status": status,
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "thresholds": {"min_liquidation_distance_bps_warn": warn_bps, "min_liquidation_distance_bps_critical": critical_bps},
        "metrics": {
            "positions_count": len(per_symbol),
            "min_liquidation_distance_bps": float(min_dist) if min_dist is not None else None,
            "below_warn_count": int(below_warn),
            "below_critical_count": int(below_critical),
        },
        "positions": per_symbol[:50],
        "limitations": [
            "This report depends on Binance positionRisk fields (markPrice/liquidationPrice).",
            "Isolated/Cross margin semantics may affect liquidationPrice interpretation.",
        ],
        "ok": status in {"PASS", "WARN"},
    }


def _render_md(rep: dict) -> str:
    lines = [
        "# Position Risk Summary",
        "",
        f"- ts_ms: {rep.get('ts_ms')}",
        f"- status: {rep.get('status')}",
        f"- min_liquidation_distance_bps: {(rep.get('metrics') or {}).get('min_liquidation_distance_bps') if isinstance(rep.get('metrics', {}), dict) else None}",
        "",
        "## Reasons",
        *([f"- {x}" for x in (rep.get("reasons") or [])] or ["- (none)"]),
        "",
        "## Warnings",
        *([f"- {x}" for x in (rep.get("warnings") or [])] or ["- (none)"]),
        "",
        "## Suggested Actions",
        *([f"- {a.get('action')}: {a.get('reason')}" for a in (rep.get("suggested_actions") or []) if isinstance(a, dict)] or ["- (none)"]),
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/position_risk_policy.json")
    ap.add_argument("--write-report", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    out_root = Path(out_dir).resolve()
    if bool(args.write_report):
        _write_json(out_root / "position_risk_report.json", rep)
    if bool(args.write_md):
        (out_root / "position_risk_summary.md").write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())

