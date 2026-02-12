import os
from datetime import datetime
from pathlib import Path
import json
import hashlib
import re

import pandas as pd


def _is_yes(x: str | None) -> bool:
    return str(x or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _load_effective_cost_floor_sizing(output_dir: str) -> dict:
    out_root = Path(str(output_dir)).resolve()
    rep_path = out_root / "effective_cost_floor_report.json"
    if not rep_path.exists():
        return {"present": False}
    try:
        rep = json.loads(rep_path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return {"present": False}
    if not isinstance(rep, dict):
        return {"present": False}
    floor = rep.get("effective_cost_floor_bps", None)
    thresholds = rep.get("thresholds", {}) if isinstance(rep.get("thresholds", {}), dict) else {}
    warn_bps = float(thresholds.get("warn_bps", float(os.environ.get("EFFECTIVE_COST_FLOOR_WARN_BPS", "8.0") or "8.0")))
    critical_bps = float(thresholds.get("critical_bps", float(os.environ.get("EFFECTIVE_COST_FLOOR_CRITICAL_BPS", "12.0") or "12.0")))
    sizing = rep.get("sizing", {}) if isinstance(rep.get("sizing", {}), dict) else {}
    min_mult = float(sizing.get("min_mult", float(os.environ.get("EFFECTIVE_COST_FLOOR_SIZING_MIN_MULT", "0.25") or "0.25")))
    try:
        from tools.effective_cost_floor_report import compute_size_mult
    except Exception:
        compute_size_mult = None
    size_mult = None
    if callable(compute_size_mult):
        size_mult = compute_size_mult(
            effective_cost_floor_bps=(float(floor) if floor is not None else None),
            warn_bps=float(warn_bps),
            critical_bps=float(critical_bps),
            min_mult=float(min_mult),
        )
    return {
        "present": True,
        "path": rep_path.as_posix(),
        "effective_cost_floor_bps": floor,
        "thresholds": {"warn_bps": warn_bps, "critical_bps": critical_bps},
        "min_mult": min_mult,
        "size_mult": size_mult,
    }


def _normalize_plan_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    ren = {}
    for src, dst in {
        "symbol": "Symbol",
        "ticker": "Symbol",
        "weight": "Weight",
        "strategy": "Strategy",
    }.items():
        if src in df.columns and dst not in df.columns:
            ren[src] = dst
    if ren:
        df = df.rename(columns=ren)
    if "Symbol" in df.columns:
        s = df["Symbol"].astype(str).str.strip().str.upper()
        s = s.str.replace(" ", "", regex=False)
        s = s.str.replace("\t", "", regex=False)
        df["Symbol"] = s
    return df


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _filter_valid_symbols(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    if df is None or df.empty or "Symbol" not in df.columns:
        return df, []
    pat = str(os.environ.get("PLAN_SYMBOL_REGEX", "") or "").strip()
    if not pat:
        pat = r"^([A-Z0-9]{2,30}USDT|[A-Z0-9]{2,30}/USDT)$"
    try:
        re.compile(pat)
    except Exception:
        pat = r"^([A-Z0-9]{2,30}USDT|[A-Z0-9]{2,30}/USDT)$"
    s = df["Symbol"].astype(str).str.strip()
    ok = s.str.match(pat)
    dropped = sorted(set(s[~ok].tolist()))
    return df.loc[ok].copy(), dropped


def _load_pump_fade_candidates(output_dir: str) -> pd.DataFrame:
    p = str(os.environ.get("PUMP_FADE_CANDIDATES_CSV", "") or "").strip()
    if not p:
        cand = Path(str(output_dir)) / "pump_fade_canary.csv"
        if cand.exists():
            p = str(cand)
    if not p or not Path(p).exists():
        return pd.DataFrame()
    try:
        df = pd.read_csv(p)
    except Exception:
        return pd.DataFrame()
    if df is None or df.empty:
        return pd.DataFrame()
    if "Symbol" not in df.columns and "symbol" in df.columns:
        df = df.rename(columns={"symbol": "Symbol"})
    if "Symbol" not in df.columns:
        return pd.DataFrame()

    rename_map = {
        "edge_score": "PumpFadeEdgeScore",
        "pump_fade_score": "PumpFadeScore",
        "regime_risk_score": "PumpFadeRegimeRiskScore",
        "funding_pay_rate": "PumpFadeFundingPayRate",
        "cost_bps_roundtrip": "PumpFadeEdgeCostBps",
        "pump_fade_eligible": "PumpFadeEligible",
        "pump_fade_no_go_reason": "PumpFadeNoGoReason",
    }
    for src, dst in rename_map.items():
        if src in df.columns and dst not in df.columns:
            df[dst] = df[src]

    keep = ["Symbol"] + [v for v in rename_map.values() if v in df.columns]
    out = df[keep].copy()
    out["Symbol"] = out["Symbol"].astype(str)
    for c in keep[1:]:
        out[c] = pd.to_numeric(out[c], errors="coerce")
    return out


def _load_pump_fade_gate_mult(output_dir: str) -> tuple[float | None, bool | None]:
    p = Path(str(output_dir)) / "pump_fade_gate_report.json"
    if not p.exists():
        return None, None
    try:
        obj = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return None, None
    if not isinstance(obj, dict):
        return None, None
    ok = obj.get("ok", None)
    if ok is not None:
        ok = bool(ok)
    mult = obj.get("decision_weight_mult", None)
    try:
        mult_f = float(mult) if mult is not None else None
    except Exception:
        mult_f = None
    return mult_f, ok


def main():
    output_dir = os.environ.get("OUTPUT_DIR", "reports")
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    trade_plan = os.environ.get("TRADE_PLAN")
    instructions = os.environ.get("DAILY_INSTRUCTIONS")
    total_capital_budget = float(os.environ.get("TOTAL_CAPITAL_BUDGET", "10000"))
    leverage = float(os.environ.get("LEVERAGE", "1.0"))
    strategy_allocation_path = str(os.environ.get("STRATEGY_ALLOCATION_PATH", "") or "").strip()

    df_plan = pd.DataFrame()
    df_ins = pd.DataFrame()
    if trade_plan and Path(trade_plan).exists():
        try:
            df_plan = pd.read_csv(trade_plan)
        except Exception:
            df_plan = pd.DataFrame()
    if instructions and Path(instructions).exists():
        try:
            df_ins = pd.read_csv(instructions)
        except Exception:
            df_ins = pd.DataFrame()
    df_plan = _normalize_plan_df(df_plan)
    df_ins = _normalize_plan_df(df_ins)
    if not df_ins.empty and "Symbol" in df_ins.columns and not df_plan.empty and "Symbol" in df_plan.columns:
        df = df_plan.merge(df_ins, on="Symbol", how="left")
    else:
        df = df_plan if not df_plan.empty else pd.DataFrame(columns=["Symbol"])

    if df.empty:
        df = pd.DataFrame(columns=["Symbol"])

    df_pf = _load_pump_fade_candidates(str(output_dir))
    if not df_pf.empty:
        df = df.merge(df_pf, on="Symbol", how="left")

    if "Weight" not in df.columns:
        df["Weight"] = 0.0
    if "Strategy" not in df.columns:
        df["Strategy"] = ""
    df["Strategy"] = df["Strategy"].astype(str)
    if "PumpFadeEligible" in df.columns:
        el = pd.to_numeric(df["PumpFadeEligible"], errors="coerce").fillna(0.0)
        w = pd.to_numeric(df["Weight"], errors="coerce").fillna(0.0)
        tag = (df["Strategy"].astype(str).str.strip() == "") & (el >= 1.0) & (w > 0.0)
        df.loc[tag, "Strategy"] = "pump_fade"
    w = pd.to_numeric(df["Weight"], errors="coerce").fillna(0.0)
    tag_core = (df["Strategy"].astype(str).str.strip() == "") & (w > 0.0)
    df.loc[tag_core, "Strategy"] = "core"

    df, dropped_symbols = _filter_valid_symbols(df)
    weight_sum_before = float(pd.to_numeric(df["Weight"], errors="coerce").fillna(0.0).sum()) if not df.empty else 0.0
    renormalized = False
    if not df.empty and str(os.environ.get("RENORMALIZE_WEIGHTS_ON_SYMBOL_DROP", "1") or "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "y",
        "on",
    }:
        w = pd.to_numeric(df["Weight"], errors="coerce").fillna(0.0)
        s = float(w.sum())
        if s > 0 and abs(s - 1.0) > 1e-9:
            df["Weight"] = (w / s).astype(float)
            renormalized = True

    now = datetime.utcnow()
    date = now.strftime("%Y%m%d")
    if strategy_allocation_path:
        try:
            from tools.strategy_portfolio import apply_strategy_allocation
        except Exception:
            apply_strategy_allocation = None
        if apply_strategy_allocation is not None:
            df = apply_strategy_allocation(
                df,
                output_dir=str(output_dir),
                date=str(date),
                total_capital_budget=float(total_capital_budget),
                leverage=float(leverage),
                strategy_allocation_path=strategy_allocation_path,
            )
            if "Strategy" not in df.columns:
                df["Strategy"] = ""
            df["Strategy"] = df["Strategy"].astype(str)
            w = pd.to_numeric(df["Weight"], errors="coerce").fillna(0.0)
            tag_core = (df["Strategy"].astype(str).str.strip() == "") & (w > 0.0)
            df.loc[tag_core, "Strategy"] = "core"

    pf_mult, pf_gate_ok = _load_pump_fade_gate_mult(str(output_dir))
    df["PumpFadeGateOk"] = pf_gate_ok if pf_gate_ok is not None else ""
    df["PumpFadeDecisionWeightMult"] = pf_mult if pf_mult is not None else ""
    df["PumpFadeAppliedWeightMult"] = 1.0
    if pf_mult is not None:
        mask = df["Strategy"].astype(str).str.strip().str.lower().isin({"pump_fade", "pumpfade", "pump-fade"})
        df.loc[mask, "Weight"] = pd.to_numeric(df.loc[mask, "Weight"], errors="coerce").fillna(0.0) * float(pf_mult)
        df.loc[mask, "PumpFadeAppliedWeightMult"] = float(pf_mult)

    df["Capital"] = (pd.to_numeric(df["Weight"], errors="coerce").fillna(0.0) * float(total_capital_budget)).astype(float)
    applied_cost_floor_sizing = False
    effective_cost_floor_sizing = _load_effective_cost_floor_sizing(str(output_dir))
    enable_cost_floor_sizing = _is_yes(os.environ.get("APPLY_EFFECTIVE_COST_FLOOR_SIZING", "0"))
    if enable_cost_floor_sizing and bool(effective_cost_floor_sizing.get("present", False)):
        size_mult = effective_cost_floor_sizing.get("size_mult", None)
        try:
            size_mult = float(size_mult) if size_mult is not None else None
        except Exception:
            size_mult = None
        if size_mult is not None and 0 < float(size_mult) <= 1.0:
            df["Capital"] = (pd.to_numeric(df["Capital"], errors="coerce").fillna(0.0) * float(size_mult)).astype(float)
            df["Weight"] = (pd.to_numeric(df["Capital"], errors="coerce").fillna(0.0) / float(total_capital_budget)).astype(float)
            applied_cost_floor_sizing = True
    df["Leverage"] = float(leverage)
    df["Mode"] = str(os.environ.get("EXECUTOR_MODE", "dry_run") or "dry_run").strip().upper()

    cols = [
        "Symbol",
        "Strategy",
        "Weight",
        "Capital",
        "Leverage",
        "MakerProbThreshold",
        "EntryOffsetBps",
        "FallbackOffsetBps",
        "AtrStopMult",
        "PumpFadeEdgeScore",
        "PumpFadeScore",
        "PumpFadeRegimeRiskScore",
        "PumpFadeFundingPayRate",
        "PumpFadeEdgeCostBps",
        "PumpFadeEligible",
        "PumpFadeNoGoReason",
        "PumpFadeGateOk",
        "PumpFadeDecisionWeightMult",
        "PumpFadeAppliedWeightMult",
        "Mode",
    ]
    for c in cols:
        if c not in df.columns:
            df[c] = ""
    df = df[cols]

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    audit_name = f"execution_plan_{date}_{now.strftime('%H%M%S')}.csv"
    out_audit = out_dir / audit_name
    out_daily = out_dir / f"execution_plan_{date}.csv"
    out_latest = out_dir / "execution_plan_latest.csv"

    if enable_cost_floor_sizing:
        _write_json(
            out_dir / "execution_plan_sizing.json",
            {
                "ts_ms": int(now.timestamp() * 1000),
                "date": date,
                "enabled": True,
                "applied": bool(applied_cost_floor_sizing),
                "effective_cost_floor": effective_cost_floor_sizing,
            },
        )

    df.to_csv(out_audit.as_posix(), index=False)
    b = out_audit.read_bytes()
    df.to_csv(out_daily.as_posix(), index=False)
    df.to_csv(out_latest.as_posix(), index=False)
    (out_dir / "execution_plan_latest.json").write_text(
        json.dumps(
            {
                "ts_ms": int(now.timestamp() * 1000),
                "date": date,
                "audit_path": out_audit.as_posix(),
                "daily_path": out_daily.as_posix(),
                "latest_path": out_latest.as_posix(),
                "sha256": _sha256_bytes(b),
                "dropped_symbols": dropped_symbols[:50],
                "dropped_symbols_count": int(len(dropped_symbols)),
                "weight_sum_before": float(weight_sum_before),
                "weight_sum_after": float(pd.to_numeric(df["Weight"], errors="coerce").fillna(0.0).sum()) if not df.empty else 0.0,
                "weights_renormalized": bool(renormalized),
                "applied_effective_cost_floor_sizing": bool(applied_cost_floor_sizing),
                "effective_cost_floor_sizing": effective_cost_floor_sizing if enable_cost_floor_sizing else None,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Saved to {out_daily.as_posix()}")
    return out_daily.as_posix()


if __name__ == "__main__":
    main()
