from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import pandas as pd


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


def _resolve_plan_path(out_root: Path, inputs_cfg: dict, plan_path_override: str | None) -> str | None:
    if str(plan_path_override or "").strip():
        p0 = Path(str(plan_path_override)).resolve()
        if p0.exists():
            return str(p0)
    p = str(os.environ.get("EXECUTION_PLAN", "") or "").strip()
    if p and Path(p).exists():
        return str(Path(p).resolve())

    latest_json = out_root / str(inputs_cfg.get("execution_plan_latest_json", "execution_plan_latest.json") or "execution_plan_latest.json")
    if latest_json.exists():
        meta = _read_json(latest_json)
        daily = str(meta.get("daily_path", "") or "").strip()
        if daily and Path(daily).exists():
            return str(Path(daily).resolve())
        latest = str(meta.get("latest_path", "") or "").strip()
        if latest and Path(latest).exists():
            return str(Path(latest).resolve())

    latest_csv = out_root / str(inputs_cfg.get("execution_plan_latest_csv", "execution_plan_latest.csv") or "execution_plan_latest.csv")
    if latest_csv.exists():
        return str(latest_csv.resolve())

    cands = sorted(out_root.glob("execution_plan_*.csv"), key=lambda x: x.stat().st_mtime if x.exists() else 0.0, reverse=True)
    if cands:
        return str(cands[0].resolve())
    return None


def build_report(output_dir: str, cfg_path: str, plan_path_override: str | None = None) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    mode = str(cfg.get("mode", "observe") or "observe").strip().lower() or "observe"
    inputs_cfg = cfg.get("inputs", {}) if isinstance(cfg.get("inputs", {}), dict) else {}
    limits_cfg = cfg.get("limits", {}) if isinstance(cfg.get("limits", {}), dict) else {}
    actions_cfg = cfg.get("actions", {}) if isinstance(cfg.get("actions", {}), dict) else {}

    plan_path = _resolve_plan_path(out_root, inputs_cfg, plan_path_override)
    if not plan_path:
        rep = {
            "schema": "concentration_budget_report_v1",
            "ts_ms": _now_ms(),
            "output_dir": out_root.as_posix(),
            "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
            "mode": mode,
            "ok_data": False,
            "status": "WARN",
            "reasons": [],
            "warnings": ["missing_execution_plan"],
            "suggested_actions": [{"action": str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper(), "reason": "missing_execution_plan"}],
            "inputs": {"execution_plan": None},
            "limits": {"max_single_symbol_share": float(limits_cfg.get("max_single_symbol_share", 0.35) or 0.35), "min_symbols": int(limits_cfg.get("min_symbols", 3) or 3)},
            "metrics": {},
            "by_symbol": [],
            "ok": True,
        }
        return rep

    df = pd.DataFrame()
    try:
        df = pd.read_csv(plan_path)
    except Exception:
        df = pd.DataFrame()
    if df is None or df.empty:
        return {
            "schema": "concentration_budget_report_v1",
            "ts_ms": _now_ms(),
            "output_dir": out_root.as_posix(),
            "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
            "mode": mode,
            "ok_data": False,
            "status": "WARN",
            "reasons": [],
            "warnings": ["empty_execution_plan"],
            "suggested_actions": [{"action": str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper(), "reason": "empty_execution_plan"}],
            "inputs": {"execution_plan": plan_path},
            "limits": {"max_single_symbol_share": float(limits_cfg.get("max_single_symbol_share", 0.35) or 0.35), "min_symbols": int(limits_cfg.get("min_symbols", 3) or 3)},
            "metrics": {},
            "by_symbol": [],
            "ok": True,
        }

    for c in ["Symbol", "Capital", "Leverage"]:
        if c not in df.columns:
            df[c] = 0.0 if c != "Symbol" else ""
    df["Symbol"] = df["Symbol"].astype(str).str.strip().str.upper()
    df["Capital"] = pd.to_numeric(df["Capital"], errors="coerce").fillna(0.0).astype(float)
    df["Leverage"] = pd.to_numeric(df["Leverage"], errors="coerce").fillna(0.0).astype(float)
    df["TargetNotional"] = (df["Capital"] * df["Leverage"]).astype(float)

    g = df.groupby("Symbol", as_index=False)["TargetNotional"].sum()
    g = g[g["Symbol"].astype(str).str.strip() != ""].copy()
    g = g.sort_values(["TargetNotional", "Symbol"], ascending=[False, True])
    total = float(g["TargetNotional"].sum()) if not g.empty else 0.0
    g["Share"] = (g["TargetNotional"] / total) if total > 0 else 0.0

    max_share = float(g["Share"].max()) if not g.empty else 0.0
    top_symbol = str(g.iloc[0]["Symbol"]) if not g.empty else ""
    symbols_count = int(g.shape[0])

    max_single = float(limits_cfg.get("max_single_symbol_share", 0.35) or 0.35)
    min_symbols = int(limits_cfg.get("min_symbols", 3) or 3)

    reasons: list[str] = []
    warnings: list[str] = []
    if symbols_count < min_symbols:
        reasons.append(f"symbols_count={symbols_count} need>={min_symbols}")
    if max_share > max_single:
        reasons.append(f"max_single_symbol_share={max_share:.4f} cap={max_single:.4f} top_symbol={top_symbol}")

    status = "PASS"
    if reasons:
        status = "FAIL"
    elif warnings:
        status = "WARN"

    suggested_actions: list[dict] = []
    warn_action = str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
    fail_action = str(actions_cfg.get("fail_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
    if status == "FAIL":
        suggested_actions.append({"action": fail_action, "reason": "concentration_budget_fail"})
        suggested_actions.append({"action": "REDUCE_POSITION_SIZE", "reason": "concentration_budget_fail"})
    if status == "WARN":
        suggested_actions.append({"action": warn_action, "reason": "concentration_budget_warn"})

    if mode == "observe" and status == "FAIL":
        status = "WARN"

    by_symbol = [
        {"symbol": str(r["Symbol"]), "target_notional": float(r["TargetNotional"]), "share": float(r["Share"])}
        for r in g[["Symbol", "TargetNotional", "Share"]].head(50).to_dict("records")
        if isinstance(r, dict)
    ]

    return {
        "schema": "concentration_budget_report_v1",
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "mode": mode,
        "ok_data": True,
        "status": status,
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "inputs": {"execution_plan": plan_path},
        "limits": {"max_single_symbol_share": max_single, "min_symbols": min_symbols},
        "metrics": {"total_target_notional": total, "symbols_count": symbols_count, "max_single_symbol_share": max_share, "top_symbol": top_symbol},
        "by_symbol": by_symbol,
        "ok": status in {"PASS", "WARN"},
    }


def _render_md(rep: dict) -> str:
    metrics = rep.get("metrics", {}) if isinstance(rep.get("metrics", {}), dict) else {}
    lines = [
        "# Concentration Budget Summary",
        "",
        f"- ts_ms: {rep.get('ts_ms')}",
        f"- status: {rep.get('status')}",
        f"- top_symbol: {metrics.get('top_symbol')}",
        f"- max_single_symbol_share: {metrics.get('max_single_symbol_share')}",
        "",
        "## Reasons",
        *([f"- {x}" for x in (rep.get("reasons") or [])] or ["- (none)"]),
        "",
        "## Suggested Actions",
        *([f"- {a.get('action')}: {a.get('reason')}" for a in (rep.get("suggested_actions") or []) if isinstance(a, dict)] or ["- (none)"]),
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--cfg", default="configs/concentration_budget_policy.json")
    ap.add_argument("--write-report", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg))
    out_root = Path(out_dir).resolve()
    if bool(args.write_report):
        _write_json(out_root / "concentration_budget_report.json", rep)
    if bool(args.write_md):
        (out_root / "concentration_budget_summary.md").write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())
