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


def _resolve_plan_path(out_root: Path, inputs_cfg: dict) -> tuple[str | None, dict]:
    ctx: dict = {"source": None}
    p = str(os.environ.get("EXECUTION_PLAN", "") or "").strip()
    if p and Path(p).exists():
        ctx["source"] = "env_EXECUTION_PLAN"
        return str(Path(p).resolve()), ctx

    latest_txt = out_root / str(inputs_cfg.get("execution_plan_latest_txt", "execution_plan_latest.txt") or "execution_plan_latest.txt")
    if latest_txt.exists():
        date = _read_text(latest_txt).strip()
        if date:
            ctx["source"] = "execution_plan_latest_txt"
            ctx["date"] = date
            cand = out_root / f"execution_plan_{date}.csv"
            if cand.exists():
                return str(cand.resolve()), ctx

    latest_json = out_root / str(inputs_cfg.get("execution_plan_latest_json", "execution_plan_latest.json") or "execution_plan_latest.json")
    if latest_json.exists():
        meta = _read_json(latest_json)
        daily = str(meta.get("daily_path", "") or "").strip()
        if daily and Path(daily).exists():
            ctx["source"] = "execution_plan_latest_json_daily"
            return str(Path(daily).resolve()), ctx
        latest = str(meta.get("latest_path", "") or "").strip()
        if latest and Path(latest).exists():
            ctx["source"] = "execution_plan_latest_json_latest"
            return str(Path(latest).resolve()), ctx

    latest_csv = out_root / str(inputs_cfg.get("execution_plan_latest_csv", "execution_plan_latest.csv") or "execution_plan_latest.csv")
    if latest_csv.exists():
        ctx["source"] = "execution_plan_latest_csv"
        return str(latest_csv.resolve()), ctx

    cands = sorted(out_root.glob("execution_plan_*.csv"), key=lambda x: x.stat().st_mtime if x.exists() else 0.0, reverse=True)
    if cands:
        ctx["source"] = "glob_latest"
        return str(cands[0].resolve()), ctx
    return None, ctx


def _symbol_notional(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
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
    return g


def _scale_symbol(df: pd.DataFrame, symbol: str, factor: float) -> pd.DataFrame:
    df = df.copy()
    m = df["Symbol"].astype(str).str.strip().str.upper() == str(symbol).strip().upper()
    df.loc[m, "Capital"] = df.loc[m, "Capital"].astype(float) * float(factor)
    return df


def _compute_scale_factor(n: float, total: float, cap: float) -> float:
    if total <= 0 or n <= 0:
        return 1.0
    if (n / total) <= cap:
        return 1.0
    denom = float(n * (1.0 - cap))
    if denom <= 0:
        return 0.0
    return float(cap * (total - n) / denom)


def build_report(output_dir: str, cfg_path: str, *, apply: bool) -> dict:
    out_root = Path(str(output_dir)).resolve()
    cfg = _read_json(Path(str(cfg_path)).resolve())
    mode = str(cfg.get("mode", "observe") or "observe").strip().lower() or "observe"
    inputs_cfg = cfg.get("inputs", {}) if isinstance(cfg.get("inputs", {}), dict) else {}
    limits_cfg = cfg.get("limits", {}) if isinstance(cfg.get("limits", {}), dict) else {}
    actions_cfg = cfg.get("actions", {}) if isinstance(cfg.get("actions", {}), dict) else {}

    plan_path, plan_ctx = _resolve_plan_path(out_root, inputs_cfg)
    if not plan_path:
        rep = {
            "schema": "concentration_sizing_report_v1",
            "ts_ms": _now_ms(),
            "output_dir": out_root.as_posix(),
            "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
            "mode": mode,
            "status": "WARN",
            "reasons": [],
            "warnings": ["missing_execution_plan"],
            "suggested_actions": [{"action": str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper(), "reason": "missing_execution_plan"}],
            "inputs": {"execution_plan": None, **plan_ctx},
            "limits": {},
            "before": {},
            "after": {},
            "applied": {"overwrite_published_plan": False, "backup_path": None},
            "ok": True,
        }
        return rep

    max_single = float(limits_cfg.get("max_single_symbol_share", 0.35) or 0.35)
    min_symbols = int(limits_cfg.get("min_symbols", 3) or 3)
    max_iter = int(limits_cfg.get("max_iterations", 20) or 20)
    tol = float(limits_cfg.get("tolerance", 1e-6) or 1e-6)
    overwrite = bool(actions_cfg.get("apply_overwrite_published_plan", False)) and bool(apply)

    try:
        df = pd.read_csv(plan_path)
    except Exception:
        df = pd.DataFrame()
    if df is None or df.empty:
        return {
            "schema": "concentration_sizing_report_v1",
            "ts_ms": _now_ms(),
            "output_dir": out_root.as_posix(),
            "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
            "mode": mode,
            "status": "WARN",
            "reasons": [],
            "warnings": ["empty_execution_plan"],
            "suggested_actions": [{"action": str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper(), "reason": "empty_execution_plan"}],
            "inputs": {"execution_plan": plan_path, **plan_ctx},
            "limits": {"max_single_symbol_share": max_single, "min_symbols": min_symbols, "max_iterations": max_iter},
            "before": {},
            "after": {},
            "applied": {"overwrite_published_plan": False, "backup_path": None},
            "ok": True,
        }

    df["Symbol"] = df.get("Symbol", "").astype(str).str.strip().str.upper()
    df["Capital"] = pd.to_numeric(df.get("Capital", 0.0), errors="coerce").fillna(0.0).astype(float)
    df["Leverage"] = pd.to_numeric(df.get("Leverage", 0.0), errors="coerce").fillna(0.0).astype(float)

    g0 = _symbol_notional(df)
    total0 = float(g0["TargetNotional"].sum()) if not g0.empty else 0.0
    max_share0 = float(g0["Share"].max()) if not g0.empty else 0.0
    top0 = str(g0.iloc[0]["Symbol"]) if not g0.empty else ""
    sym_count0 = int(g0.shape[0])

    reasons: list[str] = []
    warnings: list[str] = []
    if sym_count0 < min_symbols:
        reasons.append(f"symbols_count={sym_count0} need>={min_symbols}")

    scale_log: list[dict] = []
    df2 = df.copy()
    it = 0
    while it < max_iter:
        g = _symbol_notional(df2)
        if g.empty:
            break
        total = float(g["TargetNotional"].sum())
        max_share = float(g["Share"].max())
        if max_share <= (max_single + tol):
            break
        top = str(g.iloc[0]["Symbol"])
        n = float(g.iloc[0]["TargetNotional"])
        f = _compute_scale_factor(n, total, max_single)
        f = max(0.0, min(1.0, float(f)))
        if f >= 0.999999:
            break
        df2 = _scale_symbol(df2, top, f)
        scale_log.append({"symbol": top, "factor": f, "share_before": max_share, "total_before": total})
        it += 1

    g1 = _symbol_notional(df2)
    total1 = float(g1["TargetNotional"].sum()) if not g1.empty else 0.0
    max_share1 = float(g1["Share"].max()) if not g1.empty else 0.0
    top1 = str(g1.iloc[0]["Symbol"]) if not g1.empty else ""
    sym_count1 = int(g1.shape[0])

    fixed = bool(max_share1 <= (max_single + tol)) if sym_count0 >= min_symbols else False
    sized_name = "execution_plan_concentration_sized.csv"
    if str(plan_ctx.get("date", "") or "").strip():
        sized_name = f"execution_plan_concentration_sized_{str(plan_ctx.get('date'))}.csv"
    sized_path = out_root / sized_name
    latest_sized_path = out_root / "execution_plan_concentration_sized_latest.csv"
    try:
        df2.to_csv(sized_path, index=False)
        df2.to_csv(latest_sized_path, index=False)
    except Exception:
        pass

    applied_backup = None
    applied_overwrite = False
    if overwrite:
        try:
            src = Path(plan_path).resolve()
            backup = src.with_name(src.name + f".bak_{_now_ms()}")
            backup.write_text(_read_text(src), encoding="utf-8")
            applied_backup = backup.as_posix()
            df2.to_csv(src, index=False)
            applied_overwrite = True
        except Exception:
            applied_overwrite = False

    status = "PASS" if fixed else "FAIL"
    if mode == "observe" and status == "FAIL":
        status = "WARN"
    if status == "FAIL" and (sym_count0 < min_symbols):
        reasons.append("too_few_symbols_to_fix_concentration")
    if status == "FAIL" and (max_share0 <= (max_single + tol)):
        warnings.append("already_within_cap_no_change_needed")

    suggested_actions: list[dict] = []
    warn_action = str(actions_cfg.get("warn_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
    fail_action = str(actions_cfg.get("fail_action", "HOLD_UPGRADE") or "HOLD_UPGRADE").strip().upper()
    if status == "FAIL":
        suggested_actions.append({"action": fail_action, "reason": "concentration_sizing_fail"})
    if status == "WARN":
        suggested_actions.append({"action": warn_action, "reason": "concentration_sizing_warn"})
    if applied_overwrite:
        suggested_actions.append({"action": "CONTINUE", "reason": "concentration_sizing_overwrote_published_plan"})
    else:
        suggested_actions.append({"action": "REVIEW_SIZED_PLAN", "reason": "concentration_sizing_generated_plan"})

    return {
        "schema": "concentration_sizing_report_v1",
        "ts_ms": _now_ms(),
        "output_dir": out_root.as_posix(),
        "cfg_path": str(Path(str(cfg_path)).resolve()).replace("\\", "/"),
        "mode": mode,
        "status": status,
        "reasons": reasons,
        "warnings": warnings,
        "suggested_actions": suggested_actions,
        "inputs": {"execution_plan": plan_path, **plan_ctx},
        "outputs": {"sized_plan": sized_path.as_posix(), "sized_plan_latest": latest_sized_path.as_posix()},
        "limits": {"max_single_symbol_share": max_single, "min_symbols": min_symbols, "max_iterations": max_iter, "tolerance": tol},
        "before": {"total_target_notional": total0, "symbols_count": sym_count0, "max_single_symbol_share": max_share0, "top_symbol": top0},
        "after": {"total_target_notional": total1, "symbols_count": sym_count1, "max_single_symbol_share": max_share1, "top_symbol": top1},
        "scales": scale_log[:50],
        "applied": {"overwrite_published_plan": applied_overwrite, "backup_path": applied_backup},
        "ok": status in {"PASS", "WARN"},
    }


def _render_md(rep: dict) -> str:
    before = rep.get("before", {}) if isinstance(rep.get("before", {}), dict) else {}
    after = rep.get("after", {}) if isinstance(rep.get("after", {}), dict) else {}
    lines = [
        "# Concentration Sizing Summary",
        "",
        f"- ts_ms: {rep.get('ts_ms')}",
        f"- status: {rep.get('status')}",
        f"- before_max_share: {before.get('max_single_symbol_share')} ({before.get('top_symbol')})",
        f"- after_max_share: {after.get('max_single_symbol_share')} ({after.get('top_symbol')})",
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
    ap.add_argument("--cfg", default="configs/concentration_sizing_policy.json")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--write-report", action="store_true")
    ap.add_argument("--write-md", action="store_true")
    args = ap.parse_args()

    out_dir = str(args.output_dir or "").strip() or str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
    rep = build_report(out_dir, str(args.cfg), apply=bool(args.apply))
    out_root = Path(out_dir).resolve()
    if bool(args.write_report):
        _write_json(out_root / "concentration_sizing_report.json", rep)
    if bool(args.write_md):
        (out_root / "concentration_sizing_summary.md").write_text(_render_md(rep), encoding="utf-8")
    print(json.dumps(rep, ensure_ascii=False))
    return 0 if bool(rep.get("ok", False)) else 2


if __name__ == "__main__":
    raise SystemExit(main())

