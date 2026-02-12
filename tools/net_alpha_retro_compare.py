from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import sys
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.argv:
    sys.path.insert(0, str(_REPO_ROOT))
from tools.net_alpha import effective_cost_bps, exec_risk_penalty_bps, net_score


def _read_json(path: Path) -> dict:
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _latest_detail(out_root: Path, prefix: str) -> Path | None:
    cands = sorted(out_root.glob(f"{prefix}_plan_detail_*.json"), key=lambda p: p.name)
    return cands[-1] if cands else None


def build_report(output_dir: str, *, cfg_cost_weight_alt: float = 0.3) -> dict:
    out_root = Path(output_dir).resolve()
    # choose latest of two strategy detail files
    p1 = _latest_detail(out_root, "trendshort_expiry_overlay")
    p2 = _latest_detail(out_root, "directional_short_perp")
    detail_path = p2 or p1
    detail = _read_json(detail_path) if detail_path else {}
    rows = detail.get("universe", []) if isinstance(detail.get("universe", []), list) else []
    net_cfg = detail.get("params", {}).get("net_alpha", {}) if isinstance(detail.get("params", {}), dict) else {}
    if not isinstance(net_cfg, dict):
        net_cfg = {}
    cw_cur = float(net_cfg.get("cost_weight", 0.2) or 0.2)
    cw_alt = float(cfg_cost_weight_alt)
    cost_bps, cost_meta = effective_cost_bps(out_root, net_cfg)
    exec_pen_bps, exec_meta = exec_risk_penalty_bps(out_root, net_cfg)

    def _weights(cw: float) -> dict[str, float]:
        pairs: list[tuple[str, float]] = []
        for r in rows:
            sym = str(r.get("symbol", "") or "").strip()
            edge_bps = float(r.get("spread_bps", 0.0) or 0.0)
            mult = float(r.get("multiplier", 1.0) or 1.0)
            want_short = bool(r.get("want_short", False))
            if not sym or not want_short or edge_bps <= 0.0 or mult <= 0.0:
                continue
            score_net, _ = net_score(float(edge_bps), multiplier=float(mult), cost_bps=cost_bps, exec_pen_bps=exec_pen_bps, cost_weight=float(cw))
            if score_net > 0.0:
                pairs.append((sym, float(score_net)))
        ssum = sum(x for _, x in pairs)
        if ssum <= 0.0:
            return {k: 0.0 for k, _ in pairs}
        return {k: v / ssum for k, v in pairs}

    w_cur = _weights(cw_cur)
    w_alt = _weights(cw_alt)

    def _diff() -> list[dict]:
        syms = set(list(w_cur.keys()) + list(w_alt.keys()))
        out = []
        for s in sorted(syms):
            d = float(w_alt.get(s, 0.0)) - float(w_cur.get(s, 0.0))
            if abs(d) > 1e-6:
                out.append({"symbol": s, "delta_weight": d, "from": float(w_cur.get(s, 0.0)), "to": float(w_alt.get(s, 0.0))})
        out.sort(key=lambda x: abs(x["delta_weight"]), reverse=True)
        return out[:20]

    return {
        "ts_ms": int(__import__("time").time() * 1000),
        "output_dir": out_root.as_posix(),
        "detail_path": detail_path.as_posix() if detail_path else None,
        "cost_weight_current": float(cw_cur),
        "cost_weight_alt": float(cw_alt),
        "cost": cost_meta,
        "exec_penalty": exec_meta,
        "top_changes": _diff(),
        "weights_current": w_cur,
        "weights_alt": w_alt,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="")
    ap.add_argument("--alt-cost-weight", type=float, default=0.3)
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()
    out = str(args.output_dir or os.environ.get("OUTPUT_DIR", "reports") or "reports").strip()
    rep = build_report(out, cfg_cost_weight_alt=float(args.alt_cost_weight))
    p = Path(str(args.out_json)).resolve() if str(args.out_json or "").strip() else (Path(out) / "net_alpha_retro_compare.json")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WROTE {p.as_posix()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
