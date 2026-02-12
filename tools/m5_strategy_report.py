import json
import os
import time
from pathlib import Path

import pandas as pd


def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")


def _latest_manifest():
    runs = _output_root() / "runs"
    if not runs.exists():
        return None
    files = sorted(runs.glob("*/manifest.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def _read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path.as_posix())
    except Exception:
        return pd.DataFrame()

def _col_values(df: pd.DataFrame, col: str) -> list:
    if df is None or df.empty:
        return []
    if col not in df.columns:
        return []
    try:
        return df[col].tolist()
    except Exception:
        try:
            return list(df[col])
        except Exception:
            return []


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    if col not in df.columns:
        return pd.Series([], dtype="float64")
    return pd.to_numeric(df[col], errors="coerce")


def _summary(df: pd.DataFrame) -> dict:
    if df.empty:
        return {"rows": 0}
    ret = _num(df, "ReturnPct")
    dd = _num(df, "Max Drawdown")
    pnl_to_dd = _num(df, "PnL_to_DD")
    trades = _num(df, "Trade Count")
    good = df.copy()
    if "Trade Count" in good.columns:
        good = good[pd.to_numeric(good["Trade Count"], errors="coerce").fillna(0) > 0]

    def pct(s: pd.Series, q: float) -> float | None:
        s2 = pd.to_numeric(s, errors="coerce").dropna()
        if s2.empty:
            return None
        return float(s2.quantile(q))

    return {
        "rows": int(len(df)),
        "rows_with_trades": int(len(good)),
        "return": {
            "p10": pct(ret, 0.10),
            "p50": pct(ret, 0.50),
            "p90": pct(ret, 0.90),
            "mean": float(ret.dropna().mean()) if not ret.dropna().empty else None,
            "neg_frac": float((ret.dropna() < 0).mean()) if not ret.dropna().empty else None,
        },
        "max_drawdown": {
            "p10": pct(dd, 0.10),
            "p50": pct(dd, 0.50),
            "p90": pct(dd, 0.90),
            "mean": float(dd.dropna().mean()) if not dd.dropna().empty else None,
        },
        "pnl_to_dd": {"p50": pct(pnl_to_dd, 0.50), "mean": float(pnl_to_dd.dropna().mean()) if not pnl_to_dd.dropna().empty else None},
        "trade_count": {"p50": pct(trades, 0.50), "mean": float(trades.dropna().mean()) if not trades.dropna().empty else None},
    }


def main():
    now_ms = int(time.time() * 1000)
    manifest = _latest_manifest()
    root_out = _output_root()
    data_dir = root_out
    if manifest:
        try:
            m = json.loads(manifest.read_text(encoding="utf-8"))
            od = m.get("output_dir")
            if od:
                data_dir = Path(str(od))
        except Exception:
            pass

    rank90 = data_dir / "universe_rank_dynamic_90d.csv"
    wl90 = data_dir / "universe_whitelist_dynamic_90d.csv"
    rank30 = data_dir / "universe_rank_dynamic_30d.csv"
    wl30 = data_dir / "universe_whitelist_dynamic_30d.csv"

    df90 = _read_csv(rank90)
    df90_wl = _read_csv(wl90)
    df30 = _read_csv(rank30)
    df30_wl = _read_csv(wl30)

    top_n = 10
    cfg_path = Path("configs/m5_acceptance.json")
    overlap_k = 20
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(cfg, dict) and isinstance(cfg.get("strategy", {}), dict):
                top_n = int(cfg["strategy"].get("top_n", 10) or 10)
                overlap_k = int(cfg["strategy"].get("top_overlap_k", 20) or 20)
        except Exception:
            pass
    top90 = df90.head(top_n) if not df90.empty else pd.DataFrame()
    top90_k = df90.head(overlap_k) if (not df90.empty and overlap_k > 0) else pd.DataFrame()
    top30_k = df30.head(overlap_k) if (not df30.empty and overlap_k > 0) else pd.DataFrame()
    top90_syms = set([str(x) for x in _col_values(top90_k, "Symbol")])
    top30_syms = set([str(x) for x in _col_values(top30_k, "Symbol")])
    top_overlap = sorted(list(top90_syms & top30_syms))

    sym90_wl = set([str(x) for x in _col_values(df90_wl, "Symbol")])
    sym30_wl = set([str(x) for x in _col_values(df30_wl, "Symbol")])
    overlap = sorted(list(sym90_wl & sym30_wl))

    report = {
        "ts_ms": now_ms,
        "output_dir": str(root_out).replace("\\", "/"),
        "data_dir": str(data_dir).replace("\\", "/"),
        "inputs": {
            "rank_90d": str(rank90).replace("\\", "/"),
            "whitelist_90d": str(wl90).replace("\\", "/"),
            "rank_30d": str(rank30).replace("\\", "/"),
            "whitelist_30d": str(wl30).replace("\\", "/"),
        },
        "universe_90d": _summary(df90),
        "whitelist_90d": {"rows": int(len(df90_wl)), "symbols": sorted(list(sym90_wl))[:200]},
        "universe_30d": _summary(df30),
        "whitelist_30d": {"rows": int(len(df30_wl)), "symbols": sorted(list(sym30_wl))[:200]},
        "overlap_whitelist_30d_90d": {"count": int(len(overlap)), "symbols": overlap[:200]},
        "overlap_topk_30d_90d": {"k": int(overlap_k), "count": int(len(top_overlap)), "symbols": top_overlap[:200]},
        "top_90d": {
            "n": int(len(top90)),
            "symbols": [str(x) for x in _col_values(top90, "Symbol")][:50],
            "median_return": float(pd.to_numeric(top90.get("ReturnPct", pd.Series([], dtype="float64")), errors="coerce").dropna().median())
            if (not top90.empty and "ReturnPct" in top90.columns)
            else None,
        },
    }

    root_out.mkdir(parents=True, exist_ok=True)
    out = root_out / "m5_strategy_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {out.as_posix()}")


if __name__ == "__main__":
    main()
