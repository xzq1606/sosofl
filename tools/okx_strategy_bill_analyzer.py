from __future__ import annotations

import argparse
import csv
import json
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from tools.runtime_env import get_output_dir

def _now_ms() -> int:
    return int(time.time() * 1000)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        try:
            return path.read_text(encoding="utf-8-sig", errors="ignore")
        except Exception:
            return ""


def _to_f(x: object) -> float:
    try:
        return float(x)
    except Exception:
        return 0.0


def _parse_ts(s: str) -> int | None:
    s = str(s or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            dt = datetime.strptime(s, fmt)
            return int(dt.timestamp() * 1000)
        except Exception:
            continue
    return None


def _date_key(ts_ms: int | None, raw_time: str) -> str:
    if ts_ms is not None and ts_ms > 0:
        return datetime.utcfromtimestamp(ts_ms / 1000.0).strftime("%Y-%m-%d")
    s = str(raw_time or "").strip()
    if len(s) >= 10 and s[4] in {"-", "/"} and s[7] in {"-", "/"}:
        return s[:10].replace("/", "-")
    return "UNKNOWN"


def parse_strategy_bill(csv_path: Path) -> list[dict]:
    text = _read_text(csv_path)
    if not text.strip():
        return []
    lines = [ln for ln in text.splitlines() if ln.strip()]
    header_idx = None
    for i, ln in enumerate(lines[:200]):
        if "时间" in ln and "订单ID" in ln and "策略单类型" in ln and "余额变化" in ln and "币对名称" in ln:
            header_idx = i
            break
    if header_idx is None:
        return []
    reader = csv.DictReader(lines[header_idx:])
    out: list[dict] = []
    for r in reader:
        if isinstance(r, dict):
            out.append(r)
    return out


def build_bill_summary(rows: list[dict]) -> dict:
    per_pair: dict[str, dict] = {}
    per_day = defaultdict(lambda: {"count": 0, "net_change": 0.0, "fee_sum": 0.0, "gross_est": 0.0})
    totals = {"count": 0, "net_change": 0.0, "fee_sum": 0.0, "gross_est": 0.0}

    for r in rows:
        if not isinstance(r, dict):
            continue
        t_raw = str(r.get("时间", "") or r.get("\ufeff时间", "") or r.get("﻿时间", "") or "").strip().lstrip("\ufeff")
        ts_ms = _parse_ts(t_raw)
        pair = str(r.get("币对名称", "") or "").strip()
        if not pair:
            continue
        strategy_type = str(r.get("策略单类型", "") or "").replace("\r", "").replace("\n", "").strip()
        fee_rate = _to_f(str(r.get("手续费费率", "") or "").strip())
        fee = _to_f(str(r.get("手续费", "") or "").strip())
        currency = str(r.get("币种名称", "") or "").strip().upper()
        net = _to_f(str(r.get("余额变化", "") or "").strip())
        gross_est = float(net - fee) if currency == "USDT" else float(net)

        p = per_pair.get(pair)
        if p is None:
            p = {
                "pair": pair,
                "strategy_types": set(),
                "count": 0,
                "net_change": 0.0,
                "fee_sum": 0.0,
                "gross_est": 0.0,
                "fee_rate_min": None,
                "fee_rate_max": None,
                "ts_first_ms": None,
                "ts_last_ms": None,
            }
            per_pair[pair] = p
        p["count"] = int(p["count"]) + 1
        p["net_change"] = float(p["net_change"]) + float(net)
        if currency == "USDT":
            p["fee_sum"] = float(p["fee_sum"]) + float(fee)
            p["gross_est"] = float(p["gross_est"]) + float(gross_est)
        if strategy_type:
            p["strategy_types"].add(strategy_type)
        if fee_rate != 0.0:
            if p["fee_rate_min"] is None or fee_rate < float(p["fee_rate_min"]):
                p["fee_rate_min"] = float(fee_rate)
            if p["fee_rate_max"] is None or fee_rate > float(p["fee_rate_max"]):
                p["fee_rate_max"] = float(fee_rate)
        if ts_ms is not None:
            if p["ts_first_ms"] is None or int(ts_ms) < int(p["ts_first_ms"]):
                p["ts_first_ms"] = int(ts_ms)
            if p["ts_last_ms"] is None or int(ts_ms) > int(p["ts_last_ms"]):
                p["ts_last_ms"] = int(ts_ms)

        dk = _date_key(ts_ms, t_raw)
        per_day[dk]["count"] = int(per_day[dk]["count"]) + 1
        per_day[dk]["net_change"] = float(per_day[dk]["net_change"]) + float(net)
        if currency == "USDT":
            per_day[dk]["fee_sum"] = float(per_day[dk]["fee_sum"]) + float(fee)
            per_day[dk]["gross_est"] = float(per_day[dk]["gross_est"]) + float(gross_est)

        totals["count"] = int(totals["count"]) + 1
        totals["net_change"] = float(totals["net_change"]) + float(net)
        if currency == "USDT":
            totals["fee_sum"] = float(totals["fee_sum"]) + float(fee)
            totals["gross_est"] = float(totals["gross_est"]) + float(gross_est)

    pair_rows = []
    for pair, p in per_pair.items():
        pair_rows.append(
            {
                "pair": pair,
                "strategy_types": sorted(list(p["strategy_types"])),
                "count": int(p["count"]),
                "net_change": float(p["net_change"]),
                "fee_sum": float(p["fee_sum"]),
                "gross_est": float(p["gross_est"]),
                "fee_rate_min": p["fee_rate_min"],
                "fee_rate_max": p["fee_rate_max"],
                "ts_first_ms": p["ts_first_ms"],
                "ts_last_ms": p["ts_last_ms"],
            }
        )
    pair_rows.sort(key=lambda x: float(x.get("net_change", 0.0) or 0.0), reverse=True)

    day_rows = [{"date": k, **v} for k, v in per_day.items()]
    day_rows.sort(key=lambda x: str(x.get("date", "")))

    return {
        "ts_ms": _now_ms(),
        "schema": "okx_strategy_bill_summary_v1",
        "totals": totals,
        "per_pair": pair_rows,
        "per_day": day_rows,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bill-csv", required=True)
    ap.add_argument("--out-json", default="")
    ap.add_argument("--top", type=int, default=20)
    args = ap.parse_args()

    src = Path(str(args.bill_csv)).resolve()
    rows = parse_strategy_bill(src)
    rep = build_bill_summary(rows)
    rep["source"] = {"bill_csv": src.as_posix(), "rows": int(len(rows))}

    out_json = str(args.out_json or "").strip()
    if not out_json:
        out_json = str(Path(get_output_dir()) / "okx_priors" / "okx_strategy_bill_summary.json")
    out_path = Path(out_json).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    top_n = max(1, int(args.top))
    snap = {
        "ts_ms": rep.get("ts_ms"),
        "totals": rep.get("totals"),
        "top_pairs": rep.get("per_pair", [])[:top_n],
    }
    print(json.dumps(snap, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
