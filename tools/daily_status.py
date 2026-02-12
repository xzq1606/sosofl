import json
import os
import shutil
import time
from collections import Counter
from pathlib import Path

def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        output_dir = str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports"
        return Path(output_dir)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return ""


def _load_json(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(_read_text(path))
    except Exception:
        return None


def _load_jsonl(path: Path, limit: int = 2000) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = _read_text(path).splitlines()
    except Exception:
        return []
    if len(lines) > limit:
        lines = lines[-limit:]
    out: list[dict] = []
    for ln in lines:
        if ln.startswith("\ufeff"):
            ln = ln.lstrip("\ufeff")
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _latest_incident_dir() -> str | None:
    base = _output_root() / "incidents"
    if not base.exists():
        return None
    dirs = [p for p in base.iterdir() if p.is_dir()]
    if not dirs:
        return None
    dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return str(dirs[0]).replace("\\", "/")


def _disk_free_gb() -> float | None:
    try:
        total, used, free = shutil.disk_usage(os.getcwd())
        return round(free / (1024**3), 2)
    except Exception:
        return None


def _tail_last_dict(path: Path, limit: int = 20000) -> dict | None:
    rows = _load_jsonl(path, limit=limit)
    for x in reversed(rows):
        if isinstance(x, dict):
            return x
    return None


def _safe_int(x, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return default


def _utc_str_from_ms(ts_ms: int | None) -> str | None:
    if not ts_ms:
        return None
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(ts_ms / 1000))
    except Exception:
        return None

def _to_float(x, default: float | None = None) -> float | None:
    if x is None:
        return default
    try:
        return float(x)
    except Exception:
        return default


def _read_build_info() -> dict | None:
    root = _output_root()
    for p in [root / "build_info.json", Path.cwd() / "build_info.json"]:
        if not p.exists():
            continue
        obj = _load_json(p)
        if isinstance(obj, dict):
            return obj
    return None


def _deploy_consistency() -> dict | None:
    try:
        from tools.repo_fingerprint import compute_content_hash

        repo_dir = Path(__file__).resolve().parent.parent
        current, files = compute_content_hash(repo_dir)
    except Exception:
        return None
    bi = _read_build_info()
    expected = str((bi or {}).get("content_hash", "") or "") if isinstance(bi, dict) else ""
    if not expected:
        return {"match": None, "current_content_hash": current, "files": files}
    return {"match": expected == current, "expected_content_hash": expected, "current_content_hash": current, "files": files}

def _read_live_pnl_daily(window_days: int = 7) -> dict | None:
    root = _output_root()
    p = root / "live_pnl_daily.csv"
    if not p.exists():
        return None
    try:
        import csv

        rows = list(csv.DictReader(p.read_text(encoding="utf-8").splitlines()))
    except Exception:
        return None
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        date = str(r.get("date", "") or "").strip()
        if not date:
            continue
        net = _to_float(r.get("net_income", None), 0.0) or 0.0
        out.append({"date": date, "net_income": float(net)})
    if not out:
        return None
    tail = out[-window_days:] if window_days > 0 else out
    pnls = [float(x.get("net_income", 0.0) or 0.0) for x in tail]
    peak = 0.0
    eq = 0.0
    max_dd = 0.0
    for x in pnls:
        eq += float(x)
        peak = max(peak, eq)
        max_dd = max(max_dd, peak - eq)
    return {
        "path": p.as_posix(),
        "window_days": int(window_days),
        "days_covered": len(tail),
        "sum_net_income": float(sum(pnls)),
        "max_drawdown_abs": float(max_dd),
        "latest_date": str(tail[-1].get("date", "") or "").strip(),
    }

def _read_cost_error_band() -> dict | None:
    root = _output_root()
    p = root / "cost_deviation_report.json"
    obj = _load_json(p)
    if not isinstance(obj, dict):
        return None
    trade_notional = None
    if isinstance(obj.get("inputs", {}), dict):
        trade_notional = _to_float((obj.get("inputs", {}) or {}).get("trade_notional_usdt", None), None)
    fee_dev = None
    slip_dev = None
    if isinstance(obj.get("deviation", {}), dict):
        fee_dev = _to_float((obj.get("deviation", {}) or {}).get("fee_bps", None), None)
        slip_dev = _to_float((obj.get("deviation", {}) or {}).get("adverse_slippage_bps_mean", None), None)
    error_band_usdt = None
    if trade_notional is not None and trade_notional > 0 and (fee_dev is not None or slip_dev is not None):
        fee_err = abs(float(fee_dev)) if fee_dev is not None else 0.0
        slip_err = abs(float(slip_dev)) if slip_dev is not None else 0.0
        error_band_usdt = float(trade_notional) * (fee_err + slip_err) / 10000.0
    return {
        "path": p.as_posix(),
        "date": str(obj.get("date", "") or "").strip() or None,
        "trade_notional_usdt": trade_notional,
        "fee_bps_dev": fee_dev,
        "slippage_bps_mean_dev": slip_dev,
        "error_band_usdt": error_band_usdt,
    }

def _read_m11_drill_summary() -> dict | None:
    root = _output_root()
    p = root / "drills" / "m11" / "m11_resilience_drill_report.json"
    obj = _load_json(p)
    if not isinstance(obj, dict):
        return None
    ts_ms = _safe_int(obj.get("ts_ms", 0), 0)
    age_sec = None
    now_ms = int(time.time() * 1000)
    if ts_ms > 0:
        age_sec = int(max(0, (now_ms - ts_ms) // 1000))
    return {
        "path": p.as_posix(),
        "ts_ms": ts_ms or None,
        "age_sec": age_sec,
        "status": str(obj.get("status", "") or "").upper() or None,
        "error": obj.get("error", None),
    }

def _rollout_suggestion(now_ms: int, status: dict) -> dict:
    root = _output_root()
    health = _load_json(root / "healthcheck.json")
    pause_entries = health.get("pause_entries", None) if isinstance(health, dict) else None
    mode = health.get("mode", None) if isinstance(health, dict) else None

    recon = _tail_last_dict(root / "reconciliation_report.jsonl")
    recon_sev = str(recon.get("severity", "") or "").upper() if isinstance(recon, dict) else ""

    risk = _tail_last_dict(root / "risk_events.jsonl")
    risk_mode = str(risk.get("new_mode", "") or "").upper() if isinstance(risk, dict) else ""

    alerts2 = status.get("alerts_2h", {}) if isinstance(status.get("alerts_2h", {}), dict) else {}
    status2 = alerts2.get("status", {}) if isinstance(alerts2.get("status", {}), dict) else {}
    fail2 = _safe_int(status2.get("FAIL", 0), 0) + _safe_int(status2.get("ERROR", 0), 0)

    pnl7 = status.get("pnl_7d", None) if isinstance(status, dict) else None
    cost_band = status.get("cost_error_band", None) if isinstance(status, dict) else None
    m14 = _load_json(root / "m14_profitability_report.json")
    m11 = status.get("m11_drill", None) if isinstance(status, dict) else None

    action = "HOLD"
    reasons = []
    prereq = []

    if pause_entries is True:
        action = "PAUSE"
        reasons.append("pause_entries=true（当前处于止血/ONLY_REDUCE）")
    if recon_sev and recon_sev != "OK":
        action = "PAUSE"
        reasons.append(f"reconciliation severity={recon_sev}")
    if risk_mode and risk_mode not in {"NORMAL"}:
        action = "PAUSE" if action == "PAUSE" else "HOLD"
        reasons.append(f"risk_mode={risk_mode}")
    if fail2 > 0 and action != "PAUSE":
        action = "HOLD"
        reasons.append(f"近2小时 FAIL/ERROR={fail2}")

    if action != "PAUSE":
        has_m14 = isinstance(m14, dict) and bool(m14)
        if isinstance(pnl7, dict):
            sum_net = _to_float(pnl7.get("sum_net_income", None), None)
            dd_abs = _to_float(pnl7.get("max_drawdown_abs", None), None)
            if sum_net is not None and dd_abs is not None:
                if sum_net > 0 and dd_abs <= max(1.0, abs(sum_net) * 0.7):
                    action = "INCREASE"
                    reasons.append("近7日净收益为正且回撤可控")
                else:
                    reasons.append("近7日收益/回撤不满足放量条件")
        if isinstance(cost_band, dict) and isinstance(pnl7, dict):
            eb = _to_float(cost_band.get("error_band_usdt", None), None)
            sn = _to_float(pnl7.get("sum_net_income", None), None)
            if eb is not None and eb > 0 and sn is not None:
                if sn < eb:
                    action = "HOLD"
                    reasons.append("净收益未显著高于成本误差带")
        if not has_m14:
            prereq.append("建议至少每日跑一次 production_gate --profile prod_strict（含 M14）并留证据")
        if isinstance(m11, dict):
            st = str(m11.get("status", "") or "").upper()
            age_sec = _safe_int(m11.get("age_sec", None), -1) if m11.get("age_sec", None) is not None else None
            if st and st != "PASS":
                action = "HOLD"
                reasons.append(f"M11 演练未通过 status={st}")
            if age_sec is None or age_sec > 7 * 24 * 3600:
                prereq.append("建议至少每周跑一次 M11 韧性演练并留证据（production_gate 可选开启 REQUIRE_M11）")

    if mode and str(mode).upper() != "LIVE":
        prereq.append("运行模式切到 LIVE 后再考虑放量（否则收益不可验证）")
    prereq.append("每次只调整一个维度：标的数/预算/杠杆三选一")
    prereq.append("任何异常先止血（ops_pause on），恢复后再评估放量")

    return {"action": action, "reasons": reasons[:8], "prerequisites": prereq[:8], "ts_ms": int(now_ms)}


def _render_simple_report(status: dict) -> str:
    now_ms = _safe_int(status.get("ts_ms"))
    now_utc = _utc_str_from_ms(now_ms)

    root = _output_root()
    health = _load_json(root / "healthcheck.json")
    pause_entries = None
    mode = None
    if isinstance(health, dict):
        pause_entries = health.get("pause_entries", None)
        mode = health.get("mode", None)

    snap = _tail_last_dict(root / "live_pnl_snapshot.jsonl")
    snap_ts = _safe_int((snap or {}).get("ts_ms"), 0) if isinstance(snap, dict) else 0
    snap_age_sec = int(max(0, (now_ms - snap_ts) // 1000)) if snap_ts > 0 else None

    recon = _tail_last_dict(root / "reconciliation_report.jsonl")
    recon_sev = None
    if isinstance(recon, dict):
        recon_sev = str(recon.get("severity", "") or "").upper() or None

    risk = _tail_last_dict(root / "risk_events.jsonl")
    risk_mode = None
    if isinstance(risk, dict):
        risk_mode = str(risk.get("new_mode", "") or "").upper() or None

    alerts2 = status.get("alerts_2h", {}) if isinstance(status.get("alerts_2h", {}), dict) else {}
    alerts24 = status.get("alerts_24h", {}) if isinstance(status.get("alerts_24h", {}), dict) else {}
    status2 = alerts2.get("status", {}) if isinstance(alerts2.get("status", {}), dict) else {}
    status24 = alerts24.get("status", {}) if isinstance(alerts24.get("status", {}), dict) else {}
    fail2 = _safe_int(status2.get("FAIL", 0), 0) + _safe_int(status2.get("ERROR", 0), 0)
    fail24 = _safe_int(status24.get("FAIL", 0), 0) + _safe_int(status24.get("ERROR", 0), 0)

    overall = "OK"
    reasons = []
    if pause_entries is True:
        overall = "危险"
        reasons.append("当前处于暂停开仓（ONLY_REDUCE）")
    if recon_sev and recon_sev != "OK":
        overall = "危险"
        reasons.append(f"对账异常 severity={recon_sev}")
    if risk_mode and risk_mode not in {"NORMAL"}:
        overall = "需要关注" if overall == "OK" else overall
        reasons.append(f"风险模式={risk_mode}")
    if snap_age_sec is None:
        overall = "危险"
        reasons.append("缺少 PnL 快照产物")
    elif snap_age_sec > 180:
        overall = "需要关注" if overall == "OK" else overall
        reasons.append(f"PnL 快照过旧 age_sec={snap_age_sec}（>180）")
    if fail2 > 0:
        overall = "需要关注" if overall == "OK" else overall
        reasons.append(f"最近2小时告警 FAIL/ERROR={fail2}")

    m6 = status.get("m6_auto_verify", None)
    m6_status = None
    if isinstance(m6, dict):
        m6_status = str(m6.get("status", "") or "").upper() or None

    lines = []
    lines.append("# 每日状态（简版）")
    if now_utc:
        lines.append(f"- 生成时间：{now_utc}")
    lines.append(f"- 总体结论：{overall}")
    if reasons:
        lines.append("- 主要原因：" + "；".join(reasons))
    lines.append(f"- 运行模式：{mode if mode else 'UNKNOWN'}")
    lines.append(f"- 对账：{recon_sev if recon_sev else 'UNKNOWN'}")
    lines.append(f"- 风险模式：{risk_mode if risk_mode else 'UNKNOWN'}")
    lines.append(f"- 快照新鲜度：{(str(snap_age_sec) + 's') if snap_age_sec is not None else 'UNKNOWN'}")
    lines.append(f"- 近2小时失败数：{fail2}")
    lines.append(f"- 近24小时失败数（参考）：{fail24}")
    lines.append(f"- 最近一次长跑验收：{m6_status if m6_status else 'UNKNOWN'}")
    dep = status.get("deploy_consistency", None)
    if isinstance(dep, dict):
        m = dep.get("match", None)
        if m is True:
            lines.append("- 部署一致性：OK（代码未漂移）")
        elif m is False:
            lines.append("- 部署一致性：DRIFT（服务器代码可能与发布版本不一致）")
        else:
            lines.append("- 部署一致性：UNKNOWN（缺少 build_info.content_hash）")
    inc = status.get("latest_incident_dir", None)
    if inc:
        lines.append(f"- 最近事故包：{inc}")
    lines.append("")
    lines.append("## 下一步怎么做")
    if overall == "OK":
        lines.append("- 正常运行：继续观察即可")
    elif overall == "需要关注":
        lines.append("- 自动处理：系统会周期自检（smoke）并留证据，你可先不操作")
        lines.append("- 若快照持续过旧：检查机器休眠/网络；必要时止血：python tools/ops_pause.py on")
    else:
        lines.append("- 立即止血：python tools/ops_pause.py on")
        lines.append("- 自动处理：系统会先止血再自检（smoke）并留证据")
        if inc:
            lines.append(f"- 直接查看事故包：{inc}")
    rs = status.get("rollout_suggestion", None)
    if isinstance(rs, dict):
        action = str(rs.get("action", "") or "").strip() or "HOLD"
        lines.append(f"- 放量建议：{action}")
    pf = status.get("pump_fade", None)
    lines.append("")
    lines.append("## Pump-Fade（自动做空模块）")
    if isinstance(pf, dict):
        enabled = pf.get("enabled", None)
        wmult = pf.get("decision_weight_mult", None)
        cand = pf.get("candidates", []) if isinstance(pf.get("candidates", []), list) else []
        reasons_pf = pf.get("reasons", []) if isinstance(pf.get("reasons", []), list) else []
        if enabled is True:
            lines.append("- 今日结论：启用")
            if wmult is not None:
                lines.append(f"- 建议仓位系数：{wmult}")
            if cand:
                syms = [str(x.get("symbol")) for x in cand[:5] if isinstance(x, dict) and str(x.get("symbol", "") or "").strip()]
                lines.append("- 候选（按 edge 排序）：" + ", ".join(syms))
        elif enabled is False:
            lines.append("- 今日结论：关闭（自动降级为只出候选不下单）")
            if reasons_pf:
                lines.append("- 关闭原因：" + "；".join([str(x) for x in reasons_pf[:8] if str(x).strip()]))
        else:
            lines.append("- 今日结论：UNKNOWN（缺少门禁结论）")
    else:
        lines.append("- 今日结论：UNKNOWN（缺少 pump_fade_gate_report.json / pump_fade_canary.json）")
    lines.append("")
    return "\n".join(lines).strip() + "\n"


def _pump_fade_summary(root: Path) -> dict | None:
    gate = _load_json(root / "pump_fade_gate_report.json")
    canary = _load_json(root / "pump_fade_canary.json")
    if not isinstance(gate, dict):
        gate = {}
    if not isinstance(canary, dict):
        canary = {}
    if not gate and not canary:
        return None

    enabled = gate.get("ok", None) if gate else None
    if enabled is not None:
        enabled = bool(enabled)
    reasons = gate.get("reasons", []) if isinstance(gate.get("reasons", []), list) else []
    wmult = gate.get("decision_weight_mult", None)
    try:
        wmult = float(wmult) if wmult is not None else None
    except Exception:
        wmult = None

    results = canary.get("results", []) if isinstance(canary.get("results", []), list) else []
    cands = []
    for r in results:
        if not isinstance(r, dict):
            continue
        el = r.get("eligibility", {}) if isinstance(r.get("eligibility", {}), dict) else {}
        if not bool(el.get("eligible", False)):
            continue
        ed = r.get("edge", {}) if isinstance(r.get("edge", {}), dict) else {}
        sym = str(r.get("symbol", "") or "").strip()
        if not sym:
            continue
        cands.append({"symbol": sym, "edge_score": _to_float(ed.get("edge_score", None), 0.0)})
    cands.sort(key=lambda x: float(x.get("edge_score", 0.0) or 0.0), reverse=True)

    return {
        "enabled": enabled,
        "decision_weight_mult": wmult,
        "reasons": reasons,
        "candidates": cands[:20],
        "refs": {
            "pump_fade_gate_report": str((root / "pump_fade_gate_report.json").as_posix()),
            "pump_fade_canary": str((root / "pump_fade_canary.json").as_posix()),
            "pump_fade_stability_matrix": str((root / "pump_fade_stability_matrix.json").as_posix()),
        },
    }


def _alerts_stats(hours: float = 24.0) -> dict:
    now_ms = int(time.time() * 1000)
    cutoff_ms = now_ms - int(hours * 3600 * 1000)
    alerts = _load_jsonl(_output_root() / "alerts.jsonl", limit=20000)
    recent = []
    for a in alerts:
        try:
            ts_ms = int(a.get("ts_ms", 0) or 0)
        except Exception:
            ts_ms = 0
        if ts_ms >= cutoff_ms:
            recent.append(a)
    kind = Counter()
    status = Counter()
    for a in recent:
        kind[str(a.get("kind", "UNKNOWN"))] += 1
        status[str(a.get("status", ""))] += 1
    return {
        "window_hours": hours,
        "rows": len(recent),
        "kinds": dict(kind.most_common(50)),
        "status": dict(status.most_common(20)),
    }


def main():
    now_ms = int(time.time() * 1000)
    root = _output_root()
    m6 = _load_json(root / "m6_auto_verify.json")
    latest_manifest = None
    runs = root / "runs"
    if runs.exists():
        manifests = sorted(runs.glob("*/manifest.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        if manifests:
            latest_manifest = str(manifests[0]).replace("\\", "/")

    status = {
        "ts_ms": now_ms,
        "latest_manifest": latest_manifest,
        "latest_incident_dir": _latest_incident_dir(),
        "m6_auto_verify": m6 if isinstance(m6, dict) else None,
        "alerts_2h": _alerts_stats(2.0),
        "alerts_24h": _alerts_stats(24.0),
        "disk_free_gb": None,
        "attribution": None,
        "pnl_7d": None,
        "cost_error_band": None,
        "m14_profitability_report": None,
        "m11_drill": None,
        "rollout_suggestion": None,
        "pump_fade": None,
        "build_info": _read_build_info(),
        "deploy_consistency": _deploy_consistency(),
    }

    status["disk_free_gb"] = _disk_free_gb()
    try:
        from tools.daily_attribution import write_daily_attribution

        date_ymd = time.strftime("%Y-%m-%d", time.gmtime(now_ms / 1000))
        rep = write_daily_attribution(str(root).replace("\\", "/"), date_ymd)
        totals = rep.get("totals", {}) if isinstance(rep.get("totals", {}), dict) else {}
        cov = rep.get("coverage", {}) if isinstance(rep.get("coverage", {}), dict) else {}
        top = rep.get("top_symbols", []) if isinstance(rep.get("top_symbols", []), list) else []
        status["attribution"] = {
            "date": date_ymd,
            "net_income": totals.get("net_income", None),
            "funding": totals.get("funding", None),
            "fees": totals.get("fees", None),
            "realized_pnl": totals.get("realized_pnl", None),
            "coverage": cov,
            "top_symbols": [{"symbol": x.get("symbol"), "net_income": x.get("net_income")} for x in top[:5] if isinstance(x, dict)],
        }
    except Exception:
        status["attribution"] = None

    try:
        from tools.cost_assumptions import write_cost_assumptions
        from tools.cost_deviation_report import write_cost_deviation_report

        write_cost_assumptions(str(root))
        write_cost_deviation_report(str(root), date=time.strftime("%Y-%m-%d", time.gmtime(now_ms / 1000)))
        status["cost_deviation_report"] = str((root / "cost_deviation_report.json").as_posix())
    except Exception:
        status["cost_deviation_report"] = None

    status["pnl_7d"] = _read_live_pnl_daily(7)
    status["cost_error_band"] = _read_cost_error_band()
    m14p = _load_json(root / "m14_profitability_report.json")
    status["m14_profitability_report"] = m14p if isinstance(m14p, dict) else None
    status["m11_drill"] = _read_m11_drill_summary()
    status["rollout_suggestion"] = _rollout_suggestion(now_ms, status)
    status["pump_fade"] = _pump_fade_summary(root)
    try:
        from tools.ops_stats_report import build_report

        status["ops_stats_report"] = build_report(str(root).replace("\\", "/"))
    except Exception:
        status["ops_stats_report"] = None

    root.mkdir(parents=True, exist_ok=True)
    (root / "daily_status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    (root / "daily_status_simple.md").write_text(_render_simple_report(status), encoding="utf-8")
    try:
        (root / "ops_stats_report.json").write_text(json.dumps(status.get("ops_stats_report"), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception:
        pass
    print(f"WROTE {(root / 'daily_status.json').as_posix()}")


if __name__ == "__main__":
    main()
