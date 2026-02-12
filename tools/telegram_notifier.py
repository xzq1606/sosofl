import argparse
import base64
import hashlib
import hmac
import json
import os
import smtplib
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from email.message import EmailMessage

sys.path.append(str(Path(__file__).resolve().parents[1]))


def _output_root() -> Path:
    try:
        from tools.runtime_env import get_output_dir

        return Path(get_output_dir())
    except Exception:
        return Path(str(os.environ.get("OUTPUT_DIR", "reports") or "reports").strip() or "reports")

def _state_root() -> Path:
    try:
        from tools.runtime_env import get_state_dir

        return Path(get_state_dir())
    except Exception:
        return _output_root()


def _now_ms() -> int:
    return int(time.time() * 1000)


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _write_json(path: Path, obj: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def _read_new_jsonl(path: Path, offset: int) -> tuple[list[dict], int]:
    if not path.exists():
        return [], 0
    size = 0
    try:
        size = path.stat().st_size
    except Exception:
        size = 0
    if offset < 0 or offset > size:
        offset = 0
    out: list[dict] = []
    with path.open("rb") as f:
        f.seek(offset, 0)
        data = f.read()
        new_off = f.tell()
    try:
        text = data.decode("utf-8", errors="ignore")
    except Exception:
        return [], new_off
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        if ln.startswith("\ufeff"):
            ln = ln.lstrip("\ufeff")
        try:
            obj = json.loads(ln)
        except Exception:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out, new_off


def _is_yes(v: str | None) -> bool:
    return str(v or "").strip().lower() in {"1", "true", "yes", "y", "on"}

def _load_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return {}
    for raw in text.splitlines():
        ln = raw.strip()
        if not ln or ln.startswith("#"):
            continue
        if "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        k = k.strip()
        v = v.strip()
        if not k:
            continue
        out[k] = v
    return out


def _maybe_autoload_env() -> None:
    if str(os.environ.get("ALERT_NOTIFY_CHANNEL", "") or "").strip():
        return
    for p in (Path("/etc/quant-sosofl/env.alerts_phase_e"), Path("/etc/quant-sosofl/env.phase_e")):
        for k, v in _load_env_file(p).items():
            if k not in os.environ and v is not None:
                os.environ[k] = v


def _channel() -> str:
    return str(os.environ.get("ALERT_NOTIFY_CHANNEL", "telegram") or "telegram").strip().lower()


def _enabled() -> bool:
    if not _is_yes(os.environ.get("ALERT_NOTIFY_ENABLED", "0")):
        return False
    ch = _channel()
    if ch == "telegram":
        token = str(os.environ.get("TELEGRAM_BOT_TOKEN", "") or "").strip()
        token_file = str(os.environ.get("TELEGRAM_BOT_TOKEN_FILE", "") or "").strip()
        if not token and token_file:
            try:
                token = Path(token_file).read_text(encoding="utf-8").strip()
            except Exception:
                token = ""
        return bool(token) and bool(str(os.environ.get("TELEGRAM_CHAT_ID", "") or "").strip())
    if ch == "webhook":
        return bool(str(os.environ.get("ALERT_WEBHOOK_URL", "") or "").strip())
    if ch in {"serverchan", "server_chan"}:
        sendkey = str(os.environ.get("ALERT_SERVERCHAN_SENDKEY", "") or "").strip()
        sendkey_file = str(os.environ.get("ALERT_SERVERCHAN_SENDKEY_FILE", "") or "").strip()
        if not sendkey and sendkey_file:
            try:
                sendkey = Path(sendkey_file).read_text(encoding="utf-8").strip()
            except Exception:
                sendkey = ""
        return bool(sendkey)
    if ch in {"email", "smtp"}:
        host = str(os.environ.get("SMTP_HOST", "") or "").strip()
        to_addr = str(os.environ.get("SMTP_TO", "") or "").strip()
        from_addr = str(os.environ.get("SMTP_FROM", "") or "").strip()
        return bool(host) and bool(to_addr) and bool(from_addr)
    return False


def _send_telegram(text: str) -> tuple[bool, str]:
    token = str(os.environ.get("TELEGRAM_BOT_TOKEN", "") or "").strip()
    if not token:
        token_file = str(os.environ.get("TELEGRAM_BOT_TOKEN_FILE", "") or "").strip()
        if token_file:
            try:
                token = Path(token_file).read_text(encoding="utf-8").strip()
            except Exception:
                token = ""
    chat_id = str(os.environ.get("TELEGRAM_CHAT_ID", "") or "").strip()
    if not token or not chat_id:
        return False, "missing_token_or_chat_id"
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": "true",
    }
    data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            ok = resp.status == 200 and '"ok":true' in body.replace(" ", "").lower()
            return ok, body[:800]
    except Exception as e:
        return False, str(e)[:400]


def _send_webhook(text: str) -> tuple[bool, str]:
    url = str(os.environ.get("ALERT_WEBHOOK_URL", "") or "").strip()
    if not url:
        return False, "missing_webhook_url"
    provider = str(os.environ.get("ALERT_WEBHOOK_PROVIDER", "generic") or "generic").strip().lower()
    secret = str(os.environ.get("ALERT_WEBHOOK_SECRET", "") or "").strip()
    ts_ms = _now_ms()

    req_url = url
    payload: dict = {}
    if provider in {"feishu", "lark"}:
        payload = {"msg_type": "text", "content": {"text": text}}
        if secret:
            ts = str(int(ts_ms // 1000))
            sign = base64.b64encode(hmac.new(secret.encode("utf-8"), f"{ts}\n{secret}".encode("utf-8"), hashlib.sha256).digest()).decode(
                "utf-8"
            )
            payload["timestamp"] = ts
            payload["sign"] = sign
    elif provider in {"dingtalk", "dingding"}:
        payload = {"msgtype": "text", "text": {"content": text}}
        if secret:
            timestamp = str(int(ts_ms))
            sign = base64.b64encode(
                hmac.new(secret.encode("utf-8"), f"{timestamp}\n{secret}".encode("utf-8"), hashlib.sha256).digest()
            ).decode("utf-8")
            qs = urllib.parse.urlencode({"timestamp": timestamp, "sign": sign})
            req_url = url + ("&" if "?" in url else "?") + qs
    elif provider in {"wecom", "wework", "qywx"}:
        payload = {"msgtype": "text", "text": {"content": text}}
    else:
        payload = {"text": text, "ts_ms": ts_ms}

    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(req_url, data=data, method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            ok = 200 <= int(resp.status) < 300
            return ok, body[:800]
    except Exception as e:
        return False, str(e)[:400]


def _send_serverchan(text: str) -> tuple[bool, str]:
    sendkey = str(os.environ.get("ALERT_SERVERCHAN_SENDKEY", "") or "").strip()
    if not sendkey:
        sendkey_file = str(os.environ.get("ALERT_SERVERCHAN_SENDKEY_FILE", "") or "").strip()
        if sendkey_file:
            try:
                sendkey = Path(sendkey_file).read_text(encoding="utf-8").strip()
            except Exception:
                sendkey = ""
    if not sendkey:
        return False, "missing_sendkey"
    url = f"https://sctapi.ftqq.com/{sendkey}.send"
    payload = {"title": "quant-sosofl alert", "desp": text}
    data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8", errors="ignore")
            ok = 200 <= int(resp.status) < 300 and '"code":0' in body.replace(" ", "").lower()
            return ok, body[:800]
    except Exception as e:
        return False, str(e)[:400]


def _smtp_password() -> str:
    pwd = str(os.environ.get("SMTP_PASSWORD", "") or "").strip()
    if pwd:
        return pwd
    pwd_file = str(os.environ.get("SMTP_PASSWORD_FILE", "") or "").strip()
    if not pwd_file:
        return ""
    try:
        return Path(pwd_file).read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def _send_email(text: str) -> tuple[bool, str]:
    host = str(os.environ.get("SMTP_HOST", "") or "").strip()
    port = int(os.environ.get("SMTP_PORT", "587") or 587)
    user = str(os.environ.get("SMTP_USER", "") or "").strip()
    to_addr = str(os.environ.get("SMTP_TO", "") or "").strip()
    from_addr = str(os.environ.get("SMTP_FROM", "") or "").strip()
    use_tls = _is_yes(os.environ.get("SMTP_USE_TLS", "1"))
    use_ssl = _is_yes(os.environ.get("SMTP_USE_SSL", "0"))
    subject = str(os.environ.get("SMTP_SUBJECT", "quant-sosofl alert") or "quant-sosofl alert").strip()
    if not host or not to_addr or not from_addr:
        return False, "missing_smtp_host_to_from"

    msg = EmailMessage()
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(text)

    pwd = _smtp_password()
    try:
        if use_ssl:
            s = smtplib.SMTP_SSL(host=host, port=port, timeout=10)
        else:
            s = smtplib.SMTP(host=host, port=port, timeout=10)
        with s:
            s.ehlo()
            if use_tls and not use_ssl:
                s.starttls()
                s.ehlo()
            if user and pwd:
                s.login(user, pwd)
            s.send_message(msg)
        return True, "ok"
    except Exception as e:
        return False, str(e)[:400]

def _severity_rank(s: str) -> int:
    x = str(s or "").strip().upper()
    if x in {"CRITICAL", "P0"}:
        return 3
    if x in {"WARNING", "WARN", "P1"}:
        return 2
    if x in {"INFO", "P2"}:
        return 1
    return 0


def _min_severity() -> str:
    return str(os.environ.get("ALERT_NOTIFY_MIN_SEVERITY", "CRITICAL") or "CRITICAL").strip().upper()


def _risk_severity(r: dict) -> str:
    mode = str(r.get("new_mode", "") or "").upper()
    if mode in {"HALT"}:
        return "CRITICAL"
    if mode in {"ONLY_REDUCE"}:
        return "WARNING"
    return "INFO"


def _alert_severity(a: dict) -> str:
    sev0 = str(a.get("severity", "") or "").strip().upper()
    if sev0:
        if sev0 in {"CRITICAL", "P0"}:
            if str(a.get("kind", "") or "").strip().lower() == "phase_e_daily_gate":
                return "WARNING"
            return "CRITICAL"
        if sev0 in {"WARNING", "WARN", "P1"}:
            return "WARNING"
        if sev0 in {"INFO", "P2"}:
            return "INFO"
    status = str(a.get("status", "") or "").upper()
    note = str(a.get("note", "") or "").upper()
    kind = str(a.get("kind", "") or "").lower()
    if "watchdog_killed" in kind or "fail_fast" in kind or "system_error" in kind:
        return "CRITICAL"
    if kind == "phase_e_daily_gate" and (status in {"FAIL", "ERROR"} or note.startswith(("FAIL", "ERROR"))):
        return "WARNING"
    if status in {"FAIL", "ERROR"} or note.startswith(("FAIL", "ERROR")):
        return "WARNING"
    return "INFO"


def _severity_ok(event_sev: str) -> bool:
    return _severity_rank(event_sev) >= _severity_rank(_min_severity())


def _should_alert_alerts(a: dict) -> bool:
    kind = str(a.get("kind", "") or "").lower()
    status = str(a.get("status", "") or "").upper()
    note = str(a.get("note", "") or "").upper()
    if kind in {"supervisor_heartbeat"}:
        return False
    if kind.endswith("_start") or kind.endswith("_phase"):
        return False
    if status in {"FAIL", "ERROR"}:
        return True
    if note.startswith("FAIL") or note.startswith("ERROR"):
        return True
    if kind.endswith("_fail") or "watchdog_killed" in kind or "fail_fast" in kind:
        return True
    if kind.endswith("_end") and note.startswith("FAIL"):
        return True
    return False


def _format_alert(a: dict) -> str:
    kind = str(a.get("kind", "") or "alert")
    status = str(a.get("status", "") or "").upper()
    note = str(a.get("note", "") or "")
    run_id = str(a.get("run_id", "") or "")
    extra = []
    if "exit_code" in a:
        extra.append(f"exit_code={a.get('exit_code')}")
    if "cfg" in a:
        extra.append(f"cfg={a.get('cfg')}")
    if "cfg_path" in a:
        extra.append(f"cfg_path={a.get('cfg_path')}")
    if "reasons" in a and isinstance(a.get("reasons"), list):
        rs = [str(x) for x in (a.get("reasons") or [])][:6]
        if rs:
            extra.append("reasons=" + ",".join(rs))
    head = "ALERT"
    if status in {"FAIL", "ERROR"} or str(note).upper().startswith(("FAIL", "ERROR")):
        head = "ALERT_FAIL"
    msg = f"{head} {kind}"
    if status:
        msg += f" status={status}"
    if note:
        msg += f" note={note}"
    if run_id:
        msg += f" run_id={run_id}"
    if extra:
        msg += "\n" + " ".join(extra)
    return msg[:3500]

def _format_pipeline_snippet(out_root: Path, a: dict) -> str:
    if str((a or {}).get("kind", "") or "") != "phase_e_pipeline":
        return ""
    rep = _load_json(out_root / "pipeline_report.json")
    if not isinstance(rep, dict) or not rep:
        return ""
    stage = str(rep.get("stage", "") or "").strip().upper()
    ok = bool(rep.get("ok", False))
    freeze = bool(rep.get("freeze_change", False))
    reasons = rep.get("reasons", []) if isinstance(rep.get("reasons", []), list) else []
    steps = rep.get("steps", []) if isinstance(rep.get("steps", []), list) else []
    last_steps = [str((s or {}).get("step", "")) for s in steps[-4:] if isinstance(s, dict)]
    alpha = rep.get("alpha_canary_gate", {}) if isinstance(rep.get("alpha_canary_gate", {}), dict) else {}
    alpha_rep = alpha.get("report", {}) if isinstance(alpha.get("report", {}), dict) else {}
    plan = alpha_rep.get("plan", {}) if isinstance(alpha_rep.get("plan", {}), dict) else {}
    top1 = plan.get("top1_weight", None)
    hhi = plan.get("hhi", None)
    exg = rep.get("exec_quality_redline_gate", {}) if isinstance(rep.get("exec_quality_redline_gate", {}), dict) else {}
    exrep = exg.get("report", {}) if isinstance(exg.get("report", {}), dict) else {}
    cog = rep.get("cost_deviation_redline_gate", {}) if isinstance(rep.get("cost_deviation_redline_gate", {}), dict) else {}
    corep = cog.get("report", {}) if isinstance(cog.get("report", {}), dict) else {}
    line = f"PIPELINE ok={str(ok).lower()} freeze_change={str(freeze).lower()}"
    if stage:
        line += f" stage={stage}"
    if reasons:
        line += " reasons=" + ",".join([str(x) for x in reasons[:4]])
    if last_steps:
        line += " steps=" + ",".join([s for s in last_steps if s])
    if top1 is not None:
        try:
            line += f" top1={float(top1):.3f}"
        except Exception:
            pass
    if hhi is not None:
        try:
            line += f" hhi={float(hhi):.3f}"
        except Exception:
            pass
    if isinstance(exrep, dict) and exrep:
        ex_ok = exrep.get("ok", None)
        if ex_ok is not None:
            line += f" execq_ok={str(bool(ex_ok)).lower()}"
        st = exrep.get("stats", {}) if isinstance(exrep.get("stats", {}), dict) else {}
        tor = st.get("timeout_order_rate", {}) if isinstance(st.get("timeout_order_rate", {}), dict) else {}
        oer = st.get("order_error_rate", {}) if isinstance(st.get("order_error_rate", {}), dict) else {}
        try:
            if tor.get("p90", None) is not None:
                line += f" to_p90={float(tor.get('p90')):.4f}"
        except Exception:
            pass
        try:
            if oer.get("p90", None) is not None:
                line += f" oe_p90={float(oer.get('p90')):.4f}"
        except Exception:
            pass
    if isinstance(corep, dict) and corep:
        co_ok = corep.get("ok", None)
        if co_ok is not None:
            line += f" cost_ok={str(bool(co_ok)).lower()}"
        st = corep.get("stats", {}) if isinstance(corep.get("stats", {}), dict) else {}
        tot = st.get("total_cost_bps", {}) if isinstance(st.get("total_cost_bps", {}), dict) else {}
        try:
            if tot.get("p90", None) is not None:
                line += f" cost_p90={float(tot.get('p90')):.1f}"
        except Exception:
            pass
    return line[:350]

def _format_b_stage_snippet(out_root: Path) -> str:
    rep = _load_json(out_root / "m17_a_to_b_gate_report.json")
    if not isinstance(rep, dict) or not rep:
        return ""
    ok = bool(rep.get("ok", False))
    reasons = rep.get("reasons", []) if isinstance(rep.get("reasons", []), list) else []
    checks = rep.get("checks", {}) if isinstance(rep.get("checks", {}), dict) else {}
    win = checks.get("window", {}) if isinstance(checks.get("window", {}), dict) else {}
    alerts = checks.get("alerts", {}) if isinstance(checks.get("alerts", {}), dict) else {}
    st = alerts.get("stats", {}) if isinstance(alerts.get("stats", {}), dict) else {}
    critical = st.get("critical", None)
    last_crit = st.get("last_critical_ts_ms", None)
    line = f"B_STATUS m17_ok={str(ok).lower()} critical_48h={critical}"
    if reasons:
        line += " reasons=" + ",".join([str(x) for x in reasons[:4]])
    if win:
        wh = win.get("window_hours", None)
        if wh is not None:
            line += f" window_h={wh}"
    if last_crit:
        line += f" last_critical_ts_ms={last_crit}"
    return line[:350]


def _should_alert_risk(r: dict) -> bool:
    new_mode = str(r.get("new_mode", "") or "").upper()
    reason = str(r.get("reason", "") or "")
    if new_mode and new_mode != "NORMAL":
        return True
    if reason and reason not in {"ok"}:
        return True
    return False


def _format_risk(r: dict) -> str:
    new_mode = str(r.get("new_mode", "") or "").upper()
    reason = str(r.get("reason", "") or "")
    od = str(r.get("output_dir", "") or "")
    parts = [f"RISK new_mode={new_mode or 'UNKNOWN'}", f"reason={reason or 'UNKNOWN'}"]
    if od:
        parts.append(f"output_dir={od}")
    cf = r.get("connectivity_failure", {}) if isinstance(r.get("connectivity_failure", {}), dict) else {}
    af = r.get("api_failure", {}) if isinstance(r.get("api_failure", {}), dict) else {}
    details = []
    if cf:
        details.append(f"conn_action={cf.get('action')} conn_summary={cf.get('summary')}")
    if af:
        details.append(f"api_action={af.get('action')} api_summary={af.get('summary')}")
    msg = " ".join([p for p in parts if p])
    if details:
        msg += "\n" + "\n".join([str(x) for x in details if x])
    return msg[:3500]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--send-test", action="store_true")
    ap.add_argument("--test-text", type=str, default="")
    ap.add_argument("--throttle-sec", type=int, default=300)
    ap.add_argument("--max-per-run", type=int, default=5)
    ap.add_argument("--sleep-sec", type=int, default=30)
    args = ap.parse_args()

    _maybe_autoload_env()

    out = _output_root()
    state_path = _state_root() / "telegram_notifier_state.json"
    throttle_ms = max(5, int(args.throttle_sec)) * 1000
    max_per = max(1, int(args.max_per_run))

    while True:
        if args.send_test:
            ch = _channel()
            msg = str(args.test_text or "").strip() or f"TEST notify channel={ch} ts_ms={_now_ms()}"
            ok = False
            detail = ""
            if args.dry_run:
                print(msg)
                return
            if ch == "telegram":
                ok, detail = _send_telegram(msg)
            elif ch == "webhook":
                ok, detail = _send_webhook(msg)
            elif ch in {"serverchan", "server_chan"}:
                ok, detail = _send_serverchan(msg)
            elif ch in {"email", "smtp"}:
                ok, detail = _send_email(msg)
            print(f"notify_test channel={ch} ok={bool(ok)} detail={str(detail)[:200]}")
            return

        enabled = _enabled()
        now_ms = _now_ms()
        st = _load_json(state_path)
        files = st.get("files", {}) if isinstance(st.get("files", {}), dict) else {}
        thr = st.get("throttle", {}) if isinstance(st.get("throttle", {}), dict) else {}

        alerts_path = out / "alerts.jsonl"
        risks_path = out / "risk_events.jsonl"
        off_a = int((files.get(str(alerts_path), {}) or {}).get("offset", 0) or 0) if isinstance(files.get(str(alerts_path), {}), dict) else 0
        off_r = int((files.get(str(risks_path), {}) or {}).get("offset", 0) or 0) if isinstance(files.get(str(risks_path), {}), dict) else 0

        new_alerts, off_a2 = _read_new_jsonl(alerts_path, off_a)
        new_risks, off_r2 = _read_new_jsonl(risks_path, off_r)

        candidates: list[tuple[str, str]] = []
        for r in new_risks:
            if not _should_alert_risk(r):
                continue
            sev = _risk_severity(r)
            if not _severity_ok(sev):
                continue
            key = f"risk|{str(r.get('new_mode',''))}|{str(r.get('reason',''))}"
            candidates.append((key, _format_risk(r)))
        for a in new_alerts:
            if not _should_alert_alerts(a):
                continue
            sev = _alert_severity(a)
            if not _severity_ok(sev):
                continue
            key = f"alert|{str(a.get('kind',''))}|{str(a.get('status',''))}|{str(a.get('note',''))}"
            msg = _format_alert(a)
            snippet = _format_b_stage_snippet(out)
            if snippet:
                msg = (msg + "\n" + snippet)[:3500]
            ps = _format_pipeline_snippet(out, a)
            if ps:
                msg = (msg + "\n" + ps)[:3500]
            candidates.append((key, msg))

        to_send: list[str] = []
        for key, text in candidates:
            last = int(thr.get(key, 0) or 0)
            if last > 0 and (now_ms - last) < throttle_ms:
                continue
            thr[key] = now_ms
            to_send.append(text)
            if len(to_send) >= max_per:
                break

        files[str(alerts_path)] = {"offset": off_a2}
        files[str(risks_path)] = {"offset": off_r2}
        st["files"] = files
        st["throttle"] = thr
        st["ts_ms"] = now_ms
        _write_json(state_path, st)
        try:
            _write_json(out / "telegram_notifier_state.json", st)
        except Exception:
            pass

        if to_send and args.dry_run:
            for text in to_send:
                print(text)
        elif to_send and enabled:
            ch = _channel()
            for text in to_send:
                ok = True
                detail = ""
                if ch == "telegram":
                    ok, detail = _send_telegram(text)
                elif ch == "webhook":
                    ok, detail = _send_webhook(text)
                elif ch in {"serverchan", "server_chan"}:
                    ok, detail = _send_serverchan(text)
                elif ch in {"email", "smtp"}:
                    ok, detail = _send_email(text)
                print(f"notify channel={ch} ok={bool(ok)} detail={str(detail)[:160]}")

        if args.once:
            return
        time.sleep(max(5, int(args.sleep_sec)))


if __name__ == "__main__":
    main()
