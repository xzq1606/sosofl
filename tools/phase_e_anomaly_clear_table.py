import argparse
import json
import time
from collections import Counter
from pathlib import Path


def _utc_ms() -> int:
    return int(time.time() * 1000)


def _safe_int(x, default: int = 0) -> int:
    try:
        return int(x)
    except Exception:
        return int(default)


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _read_jsonl(path: Path, limit: int = 200000) -> list[dict]:
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return []
    if len(lines) > limit:
        lines = lines[-limit:]
    out: list[dict] = []
    for ln in lines:
        s = (ln or "").strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _cutoff_ms(days: float) -> int:
    return int(_utc_ms() - float(days) * 86400.0 * 1000.0)


def _is_forced_reason(reason: str, ignore_substrings: list[str], ignore_exact: list[str]) -> bool:
    r = str(reason or "")
    if r in set(ignore_exact or []):
        return True
    up = r.upper()
    for s in ignore_substrings or []:
        if str(s).strip() and str(s).upper() in up:
            return True
    return False


def _gate_runs(output_dir: Path, cutoff_ms: int) -> list[dict]:
    base = output_dir / "acceptance_runs"
    if not base.exists():
        return []
    out = []
    for d in base.iterdir():
        if not d.is_dir():
            continue
        rep = _read_json(d / "production_gate_report.json")
        if not isinstance(rep, dict) or not rep:
            continue
        ts = _safe_int(rep.get("ts_ms", 0), 0)
        if ts and ts < cutoff_ms:
            continue
        out.append(
            {
                "run_id": d.name,
                "ts_ms": ts or None,
                "ok": bool(rep.get("ok", False)),
                "profile": rep.get("profile", None),
                "failed": rep.get("failed", None),
                "report_path": (d / "production_gate_report.json").as_posix(),
            }
        )
    out.sort(key=lambda x: _safe_int(x.get("ts_ms", 0), 0))
    return out


def _suggestion(kind: str, reason: str) -> dict:
    k = str(kind or "").strip().upper()
    r = str(reason or "").strip()
    if k == "RISK_EVENT":
        if r.startswith("ops_pause"):
            return {
                "fix": "确认 ops_pause 的触发源（手动/auto_rollback/执行器主动pause）并消除反复触发",
                "verify": "24h REAL ONLY_REDUCE events 降到阈值内，status_snapshot.ops_pause 稳定为 false",
            }
        if r.startswith("api_fetch_failed"):
            return {
                "fix": "检查 binance_private_probe 与 connectivity 事件是否稳定 OK；排查限频/时间戳/代理/网络抖动",
                "verify": "executor_events 中 BINANCE_PRIVATE_PROBE 连续 OK，risk_events 不再出现 api_fetch_failed",
            }
        if r.startswith("connectivity_failed"):
            return {
                "fix": "检查 BINANCE_CONNECTIVITY 事件、DNS/网络、以及是否有 FORCED 演练开关残留",
                "verify": "connectivity 检测连续 OK；risk_events 不再出现 connectivity_failed",
            }
        if "time_skew" in r:
            return {"fix": "修正系统时间/ntp，或收紧 time_skew 分类与退避", "verify": "不再出现 time_skew 相关 ONLY_REDUCE/HALT"}
        return {"fix": "按 reason 归因并补充证据字段，避免 UNKNOWN", "verify": "异常可解释且频率下降"}
    if k == "GATE_FAIL":
        return {"fix": "只修 failed Top3 检查项（按出现频率排序），避免到处补洞", "verify": "gate_ok_rate>=0.9 且连续 GO"}
    if k == "SOAK_FAIL":
        return {"fix": "逐条清零 soak_summary.reasons（通常来自 gate_fail/only_reduce/产物缺失）", "verify": "soak_summary=PASS"}
    return {"fix": "", "verify": ""}


def build_report(output_dir: str, days: float, ignore_substrings: list[str], ignore_exact: list[str]) -> dict:
    root = Path(str(output_dir)).resolve()
    cutoff = _cutoff_ms(days)
    anomalies = []

    soak = _read_json(root / "soak_summary.json")
    if isinstance(soak, dict) and str(soak.get("status", "") or "").upper() == "FAIL":
        reason_list = soak.get("reasons", [])
        anomalies.append(
            {
                "kind": "SOAK_FAIL",
                "ts_ms": soak.get("ts_ms", None),
                "reason": "soak_fail",
                "details": {"reasons": reason_list, "window": soak.get("window", None), "risk": soak.get("risk", None)},
                "evidence": {"path": (root / "soak_summary.json").as_posix()},
                **_suggestion("SOAK_FAIL", "soak_fail"),
            }
        )

    gate = _gate_runs(root, cutoff)
    failed = [g for g in gate if not bool(g.get("ok", False))]
    fail_counter = Counter()
    for g in failed:
        fs = g.get("failed", None)
        if isinstance(fs, list):
            for x in fs:
                fail_counter[str(x)] += 1
    for g in failed[-30:]:
        anomalies.append(
            {
                "kind": "GATE_FAIL",
                "ts_ms": g.get("ts_ms"),
                "reason": "production_gate_no_go",
                "details": {"failed": g.get("failed"), "profile": g.get("profile")},
                "evidence": {"run_id": g.get("run_id"), "report_path": g.get("report_path")},
                **_suggestion("GATE_FAIL", "production_gate_no_go"),
            }
        )

    risk = _read_jsonl(root / "risk_events.jsonl", limit=200000)
    risk.sort(key=lambda x: _safe_int(x.get("ts_ms", 0), 0))
    for ev in risk:
        ts = _safe_int(ev.get("ts_ms", 0), 0)
        if ts < cutoff:
            continue
        mode = str(ev.get("new_mode", "") or "").upper()
        if mode not in {"ONLY_REDUCE", "HALT"}:
            continue
        reason = str(ev.get("reason", "") or "")
        forced = _is_forced_reason(reason, ignore_substrings, ignore_exact)
        anomalies.append(
            {
                "kind": "RISK_EVENT",
                "ts_ms": ts,
                "reason": reason,
                "details": {"new_mode": mode, "mode": ev.get("mode", None), "connectivity_failure": ev.get("connectivity_failure"), "api_failure": ev.get("api_failure")},
                "evidence": {"path": (root / "risk_events.jsonl").as_posix()},
                "forced": bool(forced),
                **_suggestion("RISK_EVENT", reason),
            }
        )

    only_reduce_real = [a for a in anomalies if a.get("kind") == "RISK_EVENT" and a.get("details", {}).get("new_mode") == "ONLY_REDUCE" and not bool(a.get("forced", False))]
    halt_real = [a for a in anomalies if a.get("kind") == "RISK_EVENT" and a.get("details", {}).get("new_mode") == "HALT" and not bool(a.get("forced", False))]
    top_reasons = Counter([str(a.get("reason", "") or "") for a in only_reduce_real])

    return {
        "ts_ms": _utc_ms(),
        "output_dir": root.as_posix(),
        "window_days": float(days),
        "cutoff_ms": int(cutoff),
        "summary": {
            "gate_runs": len(gate),
            "gate_fails": len(failed),
            "gate_fail_top": dict(fail_counter.most_common(10)),
            "only_reduce_real": len(only_reduce_real),
            "halt_real": len(halt_real),
            "only_reduce_real_top_reasons": dict(top_reasons.most_common(10)),
        },
        "ignore_only_reduce_reason_substrings": [str(s).upper() for s in (ignore_substrings or []) if str(s).strip()],
        "ignore_only_reduce_reasons_exact": [str(s) for s in (ignore_exact or []) if str(s).strip()],
        "anomalies": anomalies,
    }


def _to_markdown(rep: dict) -> str:
    lines = []
    lines.append(f"# Phase E 异常清零表（近{rep.get('window_days')}天）")
    lines.append("")
    s = rep.get("summary", {}) if isinstance(rep.get("summary", {}), dict) else {}
    lines.append("## 摘要")
    lines.append(f"- gate_runs: {s.get('gate_runs')}, gate_fails: {s.get('gate_fails')}")
    lines.append(f"- only_reduce_real: {s.get('only_reduce_real')}, halt_real: {s.get('halt_real')}")
    lines.append(f"- only_reduce_top: {json.dumps(s.get('only_reduce_real_top_reasons', {}), ensure_ascii=False)}")
    lines.append("")
    lines.append("## 清单")
    lines.append("| ts_ms | kind | reason | fix | verify | evidence |")
    lines.append("|---:|---|---|---|---|---|")
    for a in rep.get("anomalies", []) if isinstance(rep.get("anomalies", []), list) else []:
        ts = a.get("ts_ms")
        kind = str(a.get("kind", "") or "")
        reason = str(a.get("reason", "") or "").replace("\n", " ")
        fix = str(a.get("fix", "") or "").replace("|", " ")
        verify = str(a.get("verify", "") or "").replace("|", " ")
        ev = a.get("evidence", {})
        ev_s = json.dumps(ev, ensure_ascii=False) if isinstance(ev, dict) else ""
        lines.append(f"| {ts} | {kind} | {reason} | {fix} | {verify} | {ev_s} |")
    lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output-dir", default="reports")
    ap.add_argument("--days", type=float, default=7.0)
    ap.add_argument("--out-json", default="")
    ap.add_argument("--out-md", default="")
    ap.add_argument("--ignore-only-reduce-reason-substrings", default="FORCED")
    ap.add_argument("--ignore-only-reduce-reasons-exact", default="")
    args = ap.parse_args()

    subs = [s.strip() for s in str(args.ignore_only_reduce_reason_substrings or "").split(",") if s.strip()]
    exc = [s.strip() for s in str(args.ignore_only_reduce_reasons_exact or "").split(",") if s.strip()]

    rep = build_report(str(args.output_dir), float(args.days), subs, exc)
    root = Path(str(args.output_dir)).resolve()
    out_json = Path(str(args.out_json)).resolve() if str(args.out_json).strip() else (root / "phase_e_anomaly_clear_table.json")
    out_md = Path(str(args.out_md)).resolve() if str(args.out_md).strip() else (root / "phase_e_anomaly_clear_table.md")
    out_json.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out_md.write_text(_to_markdown(rep), encoding="utf-8")
    print(json.dumps({"ok": True, "json": out_json.as_posix(), "md": out_md.as_posix()}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
