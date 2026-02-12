import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _read_json(path: Path) -> dict:
    try:
        b = path.read_bytes()
    except Exception:
        return {}
    try:
        obj = json.loads(b.decode("utf-8", errors="ignore"))
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def apply_strategy_allocation(
    df: pd.DataFrame,
    *,
    output_dir: str,
    date: str,
    total_capital_budget: float,
    leverage: float,
    strategy_allocation_path: str,
) -> pd.DataFrame:
    ap = Path(str(strategy_allocation_path or "").strip())
    cfg = _read_json(ap) if ap else {}
    strategies = cfg.get("strategies", {})
    if not isinstance(strategies, dict) or not strategies:
        return df

    out_dir = Path(str(output_dir or "reports")).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    df2 = df.copy()
    if "Symbol" not in df2.columns:
        df2["Symbol"] = []
    if "Weight" not in df2.columns:
        df2["Weight"] = 0.0
    base_w = pd.to_numeric(df2["Weight"], errors="coerce").fillna(0.0).astype(float)
    if float(base_w.sum()) <= 0:
        base_w = pd.Series([1.0] * len(df2))
    base_w = base_w / float(base_w.sum())

    strat_rows = []
    for name, w in (strategies or {}).items():
        try:
            ww = float(w)
        except Exception:
            ww = 0.0
        if ww <= 0:
            continue
        strat_rows.append((str(name), float(ww)))
    if not strat_rows:
        return df

    total_sw = float(sum(x[1] for x in strat_rows))
    strat_rows = [(n, float(w) / total_sw) for n, w in strat_rows]

    filters_cfg = cfg.get("strategy_symbol_filters", {})
    if not isinstance(filters_cfg, dict):
        filters_cfg = {}
    exclusive = bool(cfg.get("exclusive_assignment", False))
    order_cfg = cfg.get("strategy_order", [])
    if not isinstance(order_cfg, list):
        order_cfg = []
    order_cfg = [str(x) for x in order_cfg if str(x)]
    if order_cfg:
        row_by_name = {n: w for n, w in strat_rows}
        ordered: list[tuple[str, float]] = []
        for n in order_cfg:
            if n in row_by_name:
                ordered.append((n, float(row_by_name[n])))
        for n, w in strat_rows:
            if n not in {x[0] for x in ordered}:
                ordered.append((n, float(w)))
        strat_rows = ordered

    risk_budget = cfg.get("risk_budget", {}) if isinstance(cfg.get("risk_budget", {}), dict) else {}
    max_total_notional = float(risk_budget.get("max_total_notional", 0.0) or 0.0)
    max_per_symbol_notional = float(risk_budget.get("max_per_symbol_notional", 0.0) or 0.0)
    max_per_cluster_notional = risk_budget.get("max_per_cluster_notional", None)
    max_per_cluster_notional = float(max_per_cluster_notional) if max_per_cluster_notional is not None else None
    max_per_cluster_notional_map = risk_budget.get("max_per_cluster_notional_map", {})
    if not isinstance(max_per_cluster_notional_map, dict):
        max_per_cluster_notional_map = {}

    clusters = cfg.get("clusters", {})
    if not isinstance(clusters, dict):
        clusters = {}

    per_strategy_max = cfg.get("max_per_strategy_notional", {})
    if not isinstance(per_strategy_max, dict):
        per_strategy_max = {}

    per_symbol = {}
    per_strategy = {}
    for sym in (df2["Symbol"].astype(str).tolist() if len(df2) else []):
        per_symbol[sym] = {"target_notional": 0.0, "by_strategy": {}}
    for name, _ in strat_rows:
        per_strategy[name] = {"weight_norm": 0.0, "target_notional": 0.0, "clipped_notional": 0.0}

    total_target_notional = float(total_capital_budget) * float(leverage)
    alloc_target_notional = total_target_notional
    if max_total_notional > 0:
        alloc_target_notional = min(float(alloc_target_notional), float(max_total_notional))

    def _eligible_mask(name: str) -> pd.Series:
        if len(df2) <= 0:
            return pd.Series([], dtype="bool")
        fc = filters_cfg.get(name, {})
        if not isinstance(fc, dict) or not fc:
            return pd.Series([True] * len(df2), dtype="bool")
        mask = pd.Series([True] * len(df2), dtype="bool")
        gte = fc.get("require_col_gte", {})
        if isinstance(gte, dict):
            for col, thr in gte.items():
                if str(col) not in df2.columns:
                    return pd.Series([False] * len(df2), dtype="bool")
                xs = pd.to_numeric(df2[str(col)], errors="coerce").fillna(float("-inf"))
                try:
                    t = float(thr)
                except Exception:
                    t = float("inf")
                mask = mask & (xs >= float(t))
        eq = fc.get("require_col_eq", {})
        if isinstance(eq, dict):
            for col, v in eq.items():
                if str(col) not in df2.columns:
                    return pd.Series([False] * len(df2), dtype="bool")
                xs = df2[str(col)].astype(str)
                mask = mask & (xs == str(v))
        excl = fc.get("exclude_symbols", [])
        if isinstance(excl, list) and excl:
            banned = {str(x) for x in excl if str(x)}
            mask = mask & (~df2["Symbol"].astype(str).isin(banned))
        return mask

    assigned = pd.Series([False] * len(df2), dtype="bool")
    carry_notional = 0.0
    for name, w in strat_rows:
        per_strategy[name]["weight_norm"] = float(w)
        strat_target = (float(alloc_target_notional) * float(w)) + float(carry_notional)
        carry_notional = 0.0
        try:
            cap = float(per_strategy_max.get(name, 0.0) or 0.0)
        except Exception:
            cap = 0.0
        if cap > 0:
            strat_target = min(float(strat_target), float(cap))
        per_strategy[name]["target_notional"] = float(strat_target)
        mask = _eligible_mask(name)
        if bool(exclusive):
            mask = mask & (~assigned)
        bw = base_w.copy()
        if len(mask) == len(bw):
            bw = bw.where(mask, other=0.0)
        if float(bw.sum()) <= 0:
            carry_notional = float(strat_target)
            continue
        bw = bw / float(bw.sum())
        for i, row in df2.iterrows():
            sym = str(row.get("Symbol", "") or "")
            if not sym:
                continue
            wi = float(bw.iloc[int(i)])
            if wi <= 0:
                continue
            n = float(strat_target) * float(wi)
            per_symbol[sym]["by_strategy"][name] = float(n)
            per_symbol[sym]["target_notional"] = float(per_symbol[sym]["target_notional"]) + float(n)
        if bool(exclusive):
            assigned = assigned | (bw > 0)

    for sym, item in per_symbol.items():
        tn = float(item.get("target_notional", 0.0) or 0.0)
        if max_per_symbol_notional > 0 and tn > max_per_symbol_notional:
            scale = float(max_per_symbol_notional) / float(tn) if tn > 0 else 0.0
            item["target_notional"] = float(max_per_symbol_notional)
            for k, v in dict(item.get("by_strategy", {}) or {}).items():
                item["by_strategy"][k] = float(v) * float(scale)

    if (max_per_cluster_notional is not None and max_per_cluster_notional > 0) or max_per_cluster_notional_map:
        per_cluster = {}
        for sym, item in per_symbol.items():
            c = str(clusters.get(sym, "") or "").strip() or "default"
            per_cluster.setdefault(c, 0.0)
            per_cluster[c] += float(item.get("target_notional", 0.0) or 0.0)
        for c, tot in list(per_cluster.items()):
            cap = None
            raw = max_per_cluster_notional_map.get(c, None)
            if raw is not None:
                try:
                    cap = float(raw)
                except Exception:
                    cap = None
            if cap is None:
                cap = max_per_cluster_notional
            if cap is None or cap <= 0:
                continue
            if float(tot) <= float(cap):
                continue
            scale = float(cap) / float(tot) if float(tot) > 0 else 0.0
            for sym, item in per_symbol.items():
                cc = str(clusters.get(sym, "") or "").strip() or "default"
                if cc != c:
                    continue
                item["target_notional"] = float(item.get("target_notional", 0.0) or 0.0) * float(scale)
                for k, v in dict(item.get("by_strategy", {}) or {}).items():
                    item["by_strategy"][k] = float(v) * float(scale)

    for name in list(per_strategy.keys()):
        s = 0.0
        for sym, item in per_symbol.items():
            s += float((item.get("by_strategy", {}) or {}).get(name, 0.0) or 0.0)
        per_strategy[name]["clipped_notional"] = float(s)

    df2["TargetNotional"] = df2["Symbol"].astype(str).map(lambda s: float(per_symbol.get(str(s), {}).get("target_notional", 0.0) or 0.0)).astype(float)
    df2["Capital"] = (df2["TargetNotional"] / float(leverage)) if float(leverage) > 0 else 0.0
    df2["Weight"] = (df2["Capital"] / float(total_capital_budget)) if float(total_capital_budget) > 0 else 0.0

    try:
        cfg_bytes = ap.read_bytes() if ap and ap.exists() else b""
    except Exception:
        cfg_bytes = b""
    payload = {
        "ts_utc": datetime.now(tz=timezone.utc).isoformat().replace("+00:00", "Z"),
        "date": str(date),
        "output_dir": str(output_dir),
        "strategy_allocation_path": str(strategy_allocation_path),
        "strategy_allocation_hash": _sha256_bytes(cfg_bytes) if cfg_bytes else "",
        "total_capital_budget": float(total_capital_budget),
        "leverage": float(leverage),
        "target_total_notional_requested": float(total_target_notional),
        "target_total_notional_effective": float(alloc_target_notional),
        "risk_budget": {
            "max_total_notional": float(max_total_notional),
            "max_per_symbol_notional": float(max_per_symbol_notional),
            "max_per_cluster_notional": max_per_cluster_notional,
            "max_per_cluster_notional_map": max_per_cluster_notional_map,
        },
        "clusters": clusters,
        "strategies": per_strategy,
        "symbols": per_symbol,
    }
    (out_dir / f"strategy_allocation_{date}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    df2 = df2.drop(columns=["TargetNotional"], errors="ignore")
    return df2
