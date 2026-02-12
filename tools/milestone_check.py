import json
import os
import time
import csv
from pathlib import Path


def _tail_lines(path: Path, n: int = 1):
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        return lines[-n:]
    except Exception:
        return []


def _jsonl_last(path: Path):
    lines = _tail_lines(path, 1)
    if not lines:
        return None
    try:
        return json.loads(lines[0])
    except Exception:
        return None


def _exists(p: str) -> bool:
    return Path(p).exists()

def _load_json(path: Path):
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj
    except Exception:
        return None


def _last_csv_row(path: Path):
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            return None
        return rows[-1]
    except Exception:
        return None


def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")


def main():
    checks = []

    checks.append(("M0.schema_doc", _exists("docs/event_schema.md"), "docs/event_schema.md"))
    checks.append(("M0.checklist_doc", _exists("docs/milestone_checklist.md"), "docs/milestone_checklist.md"))

    out = _output_root()
    manifest_glob = sorted((out / "runs").glob("*/manifest.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    latest_manifest = manifest_glob[0] if manifest_glob else None
    checks.append(("M0.latest_manifest", latest_manifest is not None, str(latest_manifest) if latest_manifest else f"{out.as_posix()}/runs/*/manifest.json"))

    pnl_snap = out / "live_pnl_snapshot.jsonl"
    pnl_daily = out / "live_pnl_daily.csv"
    checks.append(("M1.pnlsnapshot", pnl_snap.exists(), str(pnl_snap)))
    checks.append(("M1.pnldaily", pnl_daily.exists(), str(pnl_daily)))

    last_snap = _jsonl_last(pnl_snap) if pnl_snap.exists() else None
    if last_snap and isinstance(last_snap, dict):
        required = [
            ("ts_ms", "root"),
            ("output_dir", "root"),
            ("account", "root"),
            ("income_24h", "root"),
            ("income_since_start", "root"),
            ("today_income", "root"),
        ]
        for key, scope in required:
            checks.append((f"M1.snapshot_field.{key}", key in last_snap, scope))
    else:
        checks.append(("M1.snapshot_parse", False, str(pnl_snap)))

    recon = out / "reconciliation_report.jsonl"
    checks.append(("M2.reconciliation_report", recon.exists(), str(recon)))
    last_recon = _jsonl_last(recon) if recon.exists() else None
    if last_recon and isinstance(last_recon, dict):
        for k in ["ts_ms", "mode", "output_dir", "severity", "counts", "diffs"]:
            checks.append((f"M2.recon_field.{k}", k in last_recon, "root"))
    else:
        checks.append(("M2.recon_parse", False, str(recon)))

    risk_policy = Path("configs/risk_policy.json")
    checks.append(("M3.risk_policy", risk_policy.exists(), str(risk_policy)))
    risk_events = out / "risk_events.jsonl"
    checks.append(("M3.risk_events", risk_events.exists(), str(risk_events)))
    last_risk = _jsonl_last(risk_events) if risk_events.exists() else None
    if last_risk and isinstance(last_risk, dict):
        for k in ["ts_ms", "mode", "output_dir", "new_mode", "reason"]:
            checks.append((f"M3.risk_field.{k}", k in last_risk, "root"))
    else:
        checks.append(("M3.risk_parse", False, str(risk_events)))

    health = out / "healthcheck.json"
    checks.append(("M4.healthcheck", health.exists(), str(health)))
    last_health = _load_json(health) if health.exists() else None

    m5_cfg_env = str(os.environ.get("M5_CFG", "") or "").strip()
    m5_cfg_path = Path(m5_cfg_env) if m5_cfg_env else Path("configs/m5_acceptance.json")
    checks.append(("M5.acceptance_config", m5_cfg_path.exists(), str(m5_cfg_path)))
    m5_cfg = _load_json(m5_cfg_path) if m5_cfg_path.exists() else {}
    gates = (m5_cfg or {}).get("gates", {}) if isinstance((m5_cfg or {}).get("gates", {}), dict) else {}

    max_snapshot_age_sec = int(gates.get("max_snapshot_age_sec", 180) or 180)
    req_recon = set([str(x).upper() for x in (gates.get("require_recon_severity", ["OK"]) or [])])
    req_risk = set([str(x).upper() for x in (gates.get("require_risk_mode", ["NORMAL"]) or [])])
    req_pause_entries = bool(gates.get("require_pause_entries", False))
    req_api_ok = bool(gates.get("require_api_ok", True))
    max_positions_count = int(gates.get("max_positions_count", 0) or 0)
    max_total_notional = float(gates.get("max_total_notional", 0.0) or 0.0)
    min_income_24h_net = float(gates.get("min_income_24h_net", -1.0e18) or -1.0e18)
    ignore_ops_pause = str(os.environ.get("GATE_IGNORE_OPS_PAUSE", "")).strip().upper() in {"1", "TRUE", "YES", "Y"}

    now_ms = int(time.time() * 1000)
    if last_snap and isinstance(last_snap, dict) and "ts_ms" in last_snap:
        try:
            age_ms = now_ms - int(last_snap.get("ts_ms") or 0)
        except Exception:
            age_ms = 10**18
        checks.append(("M5.snapshot_fresh", age_ms <= max_snapshot_age_sec * 1000, f"age_ms={age_ms} cap_ms={max_snapshot_age_sec*1000}"))
        acc = last_snap.get("account", {}) if isinstance(last_snap.get("account", {}), dict) else {}
        pc = int(acc.get("positions_count", 0) or 0)
        checks.append(("M5.positions_count_ok", pc <= max_positions_count, f"positions_count={pc} cap={max_positions_count}"))
        tn = float(acc.get("total_notional", 0.0) or 0.0)
        if max_total_notional > 0:
            checks.append(("M5.total_notional_ok", tn <= max_total_notional, f"total_notional={tn} cap={max_total_notional}"))
        inc24 = last_snap.get("income_24h", {}) if isinstance(last_snap.get("income_24h", {}), dict) else {}
        net = float(inc24.get("net_income", 0.0) or 0.0)
        checks.append(("M5.income_24h_ok", net >= min_income_24h_net, f"net_income_24h={net} floor={min_income_24h_net}"))
    else:
        checks.append(("M5.snapshot_fresh", False, "missing last_snap"))

    if last_recon and isinstance(last_recon, dict):
        sev = str(last_recon.get("severity", "")).upper()
        checks.append(("M5.recon_severity_ok", sev in req_recon, f"severity={sev} allowed={sorted(req_recon)}"))
    else:
        checks.append(("M5.recon_severity_ok", False, "missing last_recon"))

    if last_risk and isinstance(last_risk, dict):
        nm = str(last_risk.get("new_mode", "")).upper()
        checks.append(("M5.risk_mode_ok", (nm in req_risk) or ignore_ops_pause, f"new_mode={nm} allowed={sorted(req_risk)} ignore_ops_pause={ignore_ops_pause}"))
    else:
        checks.append(("M5.risk_mode_ok", False, "missing last_risk"))

    if last_health and isinstance(last_health, dict):
        pe = bool(last_health.get("pause_entries", False))
        checks.append(("M5.pause_entries_ok", (pe == req_pause_entries) or ignore_ops_pause, f"pause_entries={pe} required={req_pause_entries} ignore_ops_pause={ignore_ops_pause}"))
        api = last_health.get("api", {}) if isinstance(last_health.get("api", {}), dict) else {}
        oo = str(api.get("open_orders_error", "") or "")
        pp = str(api.get("positions_error", "") or "")
        if req_api_ok:
            checks.append(("M5.api_ok", (oo == "" and pp == ""), f"open_orders_error={bool(oo)} positions_error={bool(pp)}"))
    else:
        checks.append(("M5.pause_entries_ok", False, "missing healthcheck.json"))
        checks.append(("M5.api_ok", False, "missing healthcheck.json"))

    last_daily = _last_csv_row(pnl_daily) if pnl_daily.exists() else None
    if last_daily and isinstance(last_daily, dict) and "date" in last_daily:
        checks.append(("M5.pnldaily_parse", True, f"last_date={last_daily.get('date')}"))
    else:
        checks.append(("M5.pnldaily_parse", False, str(pnl_daily)))

    m5_strategy_report = out / "m5_strategy_report.json"
    checks.append(("M5.strategy_report", m5_strategy_report.exists(), str(m5_strategy_report)))
    strat = _load_json(m5_strategy_report) if m5_strategy_report.exists() else None
    strat_cfg = (m5_cfg or {}).get("strategy", {}) if isinstance((m5_cfg or {}).get("strategy", {}), dict) else {}
    min_wl_raw = strat_cfg.get("min_whitelist_90d", 1)
    min_wl_90d = int(min_wl_raw) if min_wl_raw is not None else 1
    min_overlap = int(strat_cfg.get("min_overlap_whitelist_30d_90d", 0) or 0)
    min_top_med_raw = strat_cfg.get("min_top_90d_median_return", -1.0)
    min_top_med_ret = float(min_top_med_raw) if min_top_med_raw is not None else -1.0
    min_top_overlap = int(strat_cfg.get("min_top_overlap_30d_90d", 0) or 0)
    if strat and isinstance(strat, dict):
        wl90_rows = int(((strat.get("whitelist_90d", {}) or {}) if isinstance(strat.get("whitelist_90d", {}), dict) else {}).get("rows", 0) or 0)
        checks.append(("M5.strategy_whitelist_90d_ok", wl90_rows >= min_wl_90d, f"rows={wl90_rows} floor={min_wl_90d}"))
        ov = int(((strat.get("overlap_whitelist_30d_90d", {}) or {}) if isinstance(strat.get("overlap_whitelist_30d_90d", {}), dict) else {}).get("count", 0) or 0)
        checks.append(("M5.strategy_overlap_ok", ov >= min_overlap, f"overlap={ov} floor={min_overlap}"))
        top_ov = int(((strat.get("overlap_topk_30d_90d", {}) or {}) if isinstance(strat.get("overlap_topk_30d_90d", {}), dict) else {}).get("count", 0) or 0)
        k = ((strat.get("overlap_topk_30d_90d", {}) or {}) if isinstance(strat.get("overlap_topk_30d_90d", {}), dict) else {}).get("k", None)
        checks.append(("M5.strategy_topk_overlap_ok", top_ov >= min_top_overlap, f"overlap={top_ov} floor={min_top_overlap} k={k}"))
        top_med = (strat.get("top_90d", {}) or {}).get("median_return") if isinstance(strat.get("top_90d", {}), dict) else None
        try:
            top_med_f = float(top_med)
        except Exception:
            top_med_f = None
        checks.append(("M5.strategy_top_median_return_ok", (top_med_f is not None and top_med_f >= min_top_med_ret), f"median_return={top_med_f} floor={min_top_med_ret}"))
    else:
        checks.append(("M5.strategy_whitelist_90d_ok", False, "missing or invalid strategy report"))
        checks.append(("M5.strategy_overlap_ok", False, "missing or invalid strategy report"))
        checks.append(("M5.strategy_topk_overlap_ok", False, "missing or invalid strategy report"))
        checks.append(("M5.strategy_top_median_return_ok", False, "missing or invalid strategy report"))

    drill_cfg = (m5_cfg or {}).get("drills", {}) if isinstance((m5_cfg or {}).get("drills", {}), dict) else {}
    req_drills = bool(drill_cfg.get("require_results", True))
    drills_path = out / "m5_drill_results.json"
    if req_drills:
        checks.append(("M5.drill_results", drills_path.exists(), str(drills_path)))
        drills = _load_json(drills_path) if drills_path.exists() else None
        ok_drills = False
        bad_names: list[str] = []
        if isinstance(drills, list) and drills:
            ok_drills = all(isinstance(x, dict) and str(x.get("status", "")).upper() == "PASS" for x in drills)
            for x in drills:
                if not isinstance(x, dict):
                    continue
                st = str(x.get("status", "")).upper()
                if st != "PASS":
                    bad_names.append(str(x.get("name", "UNKNOWN")))
        detail = "all PASS" if ok_drills else f"failed={len(bad_names)} names={bad_names[:8]}"
        checks.append(("M5.drill_passed", ok_drills, detail))

    exec_cfg = (m5_cfg or {}).get("exec_quality", {}) if isinstance((m5_cfg or {}).get("exec_quality", {}), dict) else {}
    req_exec = bool(exec_cfg.get("require_report", True))
    exec_path = out / "m5_exec_quality_report.json"
    if req_exec:
        checks.append(("M5.exec_quality_report", exec_path.exists(), str(exec_path)))
        ex = _load_json(exec_path) if exec_path.exists() else None
        if isinstance(ex, dict):
            c = ex.get("counts", {}) if isinstance(ex.get("counts", {}), dict) else {}
            r = ex.get("rates", {}) if isinstance(ex.get("rates", {}), dict) else {}
            s = ex.get("adverse_slippage_bps", {}) if isinstance(ex.get("adverse_slippage_bps", {}), dict) else {}
            fills = int(c.get("fills", 0) or 0)
            min_fills = int(exec_cfg.get("min_fills", 0) or 0)
            checks.append(("M5.exec_fills_ok", fills >= min_fills, f"fills={fills} floor={min_fills}"))
            if fills >= min_fills and min_fills > 0:
                fr = float(r.get("fill_rate", 0.0) or 0.0)
                min_fr = float(exec_cfg.get("min_fill_rate", 0.0) or 0.0)
                checks.append(("M5.exec_fill_rate_ok", fr >= min_fr, f"fill_rate={fr} floor={min_fr}"))
            cr = float(r.get("cancel_rate", 0.0) or 0.0)
            max_cr = float(exec_cfg.get("max_cancel_rate", 1.0) or 1.0)
            checks.append(("M5.exec_cancel_rate_ok", cr <= max_cr, f"cancel_rate={cr} cap={max_cr}"))
            mean_slip = s.get("mean", None)
            p90_slip = s.get("p90", None)
            try:
                mean_slip_f = float(mean_slip) if mean_slip is not None else None
            except Exception:
                mean_slip_f = None
            try:
                p90_slip_f = float(p90_slip) if p90_slip is not None else None
            except Exception:
                p90_slip_f = None
            max_mean = float(exec_cfg.get("max_mean_adverse_slippage_bps", 1.0e9) or 1.0e9)
            max_p90 = float(exec_cfg.get("max_p90_adverse_slippage_bps", 1.0e9) or 1.0e9)
            if mean_slip_f is not None:
                checks.append(("M5.exec_mean_slippage_ok", mean_slip_f <= max_mean, f"mean={mean_slip_f} cap={max_mean}"))
            if p90_slip_f is not None:
                checks.append(("M5.exec_p90_slippage_ok", p90_slip_f <= max_p90, f"p90={p90_slip_f} cap={max_p90}"))
        else:
            checks.append(("M5.exec_fills_ok", False, "missing or invalid exec quality report"))

    ok = [c for c in checks if c[1]]
    bad = [c for c in checks if not c[1]]

    print("=== Milestone Check (M0-M5) ===")
    for name, passed, detail in checks:
        print(f"{'PASS' if passed else 'FAIL'}  {name}  {detail}")

    decision = "GO"
    if bad:
        decision = "NO-GO"
    if last_recon and isinstance(last_recon, dict):
        sev = str(last_recon.get("severity", "")).upper()
        if sev in {"ERROR"}:
            decision = "NO-GO"
    if last_risk and isinstance(last_risk, dict):
        nm = str(last_risk.get("new_mode", "")).upper()
        if nm in {"HALT"}:
            decision = "NO-GO"
    print(f"=== Decision: {decision} ===")

    if latest_manifest:
        try:
            m = json.loads(latest_manifest.read_text(encoding="utf-8"))
            print("latest run_id:", m.get("run_id"))
            print("latest output_dir:", m.get("output_dir"))
        except Exception:
            pass

    if last_snap:
        acc = last_snap.get("account", {}) if isinstance(last_snap, dict) else {}
        print("last snapshot ts_ms:", last_snap.get("ts_ms"))
        print("positions_count:", acc.get("positions_count"))
        print("total_notional:", acc.get("total_notional"))
        print("total_unrealized_pnl:", acc.get("total_unrealized_pnl"))

    if last_recon and isinstance(last_recon, dict):
        print("last recon severity:", last_recon.get("severity"))
        counts = last_recon.get("counts", {})
        if isinstance(counts, dict):
            print("recon open_orders:", counts.get("open_orders"))
            print("recon positions:", counts.get("positions"))
            print("recon diffs:", len(last_recon.get("diffs") or []))
    if last_risk and isinstance(last_risk, dict):
        print("last risk new_mode:", last_risk.get("new_mode"))
        print("last risk reason:", last_risk.get("reason"))


if __name__ == "__main__":
    main()
