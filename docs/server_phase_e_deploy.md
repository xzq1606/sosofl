## Phase E 服务器部署（Ubuntu 24.04 / systemd）

目标：把服务器运行形态收敛成一条清晰主线，避免旧 service/timer 干扰项目推进。

- 常驻：executor_loop（24/7）
- 定时：daily_gate（每 6 小时）+ pipeline_controller（每 2 小时，兑现 2h freshness）
- 心跳：unattended_ops_check（每 15 分钟，确保自愈/告警链路在线）
- 人工：仅 NO-GO 时介入

安全边界（策略未盈利阶段默认）：
- `EXECUTOR_MODE=DRY_RUN`
- `APPLY_EXECUTION_PLAN=1`
- `CONFIRM_EXECUTE_PLAN=0`
- `BINANCE_TESTNET=1`

### Phase E B 档（执行开关 + A→B 证据链）

当 A→B 门禁（m17 rolling 48h）满足 GO 后，进入 B 档：
- `CONFIRM_EXECUTE_PLAN=1`（允许按 execution_plan 执行；仍在 testnet）
- `M17_CFG=/opt/quant-sosofl/configs/m17_a_to_b_acceptance_rolling48.json`（A→B 滚动窗口口径）

### 0. 目录与文件约定

- Repo：`/opt/quant-sosofl`
- venv python：`/opt/quant-sosofl/.venv/bin/python`
- Phase E 输出目录：
  - `OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current`
  - `LOCK_DIR=/var/lib/quant-sosofl/phase_e_locks`

systemd 部署文件（仓库内）：
- `deploy/systemd/quant-sosofl-phasee-executor-loop.service`
- `deploy/systemd/quant-sosofl-phasee-daily-gate.service`
- `deploy/systemd/quant-sosofl-phasee-daily-gate.timer`
- `deploy/systemd/quant-sosofl-phasee-pipeline-controller.service`
- `deploy/systemd/quant-sosofl-phasee-pipeline-controller.timer`
- `deploy/systemd/quant-sosofl-phasee-unattended-ops-check.service`
- `deploy/systemd/quant-sosofl-phasee-unattended-ops-check.timer`
- `deploy/systemd/quant-sosofl-phasee-daily-status.service`
- `deploy/systemd/quant-sosofl-phasee-daily-status.timer`
- `deploy/env.phase_e.example`

### 1. 部署前检查清单（30 秒）

```bash
sudo systemctl list-units --type=service --all | grep quant-sosofl || true
sudo systemctl list-timers --all | grep quant-sosofl || true
sudo ls -al /etc/quant-sosofl/ || true
cd /opt/quant-sosofl && /opt/quant-sosofl/.venv/bin/python tools/ops_snapshot.py --pretty || true
```

### 1.1 同步式发布（推荐：release bundle + 可回滚）
适用：你在本地开发/修复后，要把代码安全同步到服务器，同时具备“可验证一致性 + 一键回滚”。

本机（Windows）执行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/release/deploy_release_windows.ps1
```

该脚本会：
- 本地生成 `release_bundle`（zip + sha256 + build_info）
- 上传到服务器 `/opt/quant-sosofl_releases/<release_id>/`
- 停止 Phase E 常驻与关键 timers → 切换 `/opt/quant-sosofl` 软链到新版本 → 运行 `release_verify` → 恢复运行
- 最后输出 `phase_e_current` 的关键产物时间戳以确认持续推进

回滚（服务器执行）：

```bash
/opt/quant-sosofl/scripts/release/rollback_release_linux.sh /opt/quant-sosofl_prev_<ts>
```

首次使用请确保脚本可执行：

```bash
chmod +x /opt/quant-sosofl/scripts/release/*.sh
/opt/quant-sosofl/scripts/release/rollback_release_linux.sh /opt/quant-sosofl_prev_<ts>
```

### 2. 停止旧 mainnet dry_run/soak 拓扑（推荐先做）

先停 timer（避免继续触发写盘/门禁）：

```bash
sudo systemctl disable --now quant-sosofl-mainnet-phase-gate.timer || true
sudo systemctl disable --now quant-sosofl-mainnet-soak-hourly-snapshot.timer || true
sudo systemctl disable --now quant-sosofl-mainnet-daily-pipeline.timer || true
sudo systemctl disable --now quant-sosofl-mainnet-daily-status.timer || true
```

再停常驻服务：

```bash
sudo systemctl disable --now quant-sosofl-mainnet-supervisor-24h.service || true
sudo systemctl disable --now quant-sosofl-mainnet-executor-loop.service || true
```

验证旧 mainnet 组件不再运行：

```bash
sudo systemctl list-units --type=service --all | grep quant-sosofl || true
sudo systemctl list-timers --all | grep quant-sosofl || true
```

### 3. 创建 Phase E 目录（隔离 OUTPUT_DIR/LOCK_DIR）

```bash
sudo mkdir -p /var/lib/quant-sosofl/phase_e_current
sudo mkdir -p /var/lib/quant-sosofl/phase_e_locks
sudo chmod 700 /var/lib/quant-sosofl/phase_e_current /var/lib/quant-sosofl/phase_e_locks
```

### 4. 安装 `/etc/quant-sosofl/env.phase_e`

```bash
sudo mkdir -p /etc/quant-sosofl
sudo cp /opt/quant-sosofl/deploy/env.phase_e.example /etc/quant-sosofl/env.phase_e
sudo sed -i 's|^OUTPUT_DIR=.*|OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current|g' /etc/quant-sosofl/env.phase_e
sudo sed -i 's|^LOCK_DIR=.*|LOCK_DIR=/var/lib/quant-sosofl/phase_e_locks|g' /etc/quant-sosofl/env.phase_e
sudo cat /etc/quant-sosofl/env.phase_e
```

检查点（必须满足）：
- `OUTPUT_DIR` 与 `LOCK_DIR` 分离且为绝对路径
- `EXECUTOR_MODE=DRY_RUN`
- `APPLY_EXECUTION_PLAN=1`
- `CONFIRM_EXECUTE_PLAN=0`
- `BINANCE_DATA_CACHE_DIR` 指向可写目录（建议放在 `$OUTPUT_DIR/temp_debug/binance_data_cache`），避免 systemd `ProtectSystem=strict` 导致数据缓存写入 repo 失败

检查点（B 档执行期开关）：
- `CONFIRM_EXECUTE_PLAN=1`
- `BINANCE_TESTNET=1`
- `M17_CFG=/opt/quant-sosofl/configs/m17_a_to_b_acceptance_rolling48.json`

### 4.5 初始化 Phase E run_dir（生成 phase_e_config + execution_plan）

`OUTPUT_DIR` 必须是一个可运行的 run_dir（包含 `phase_e_config.json` 与 `execution_plan_*.csv`）。执行一次初始化：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python tools/directional_phase_e_init.py --run-dir /var/lib/quant-sosofl/phase_e_current --profile directional_short_scale50_phase_e
```

如需把首条盈利 alpha（TrendShort+ExpiryOverlay）接入“出 plan”，改用：
```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python tools/directional_phase_e_init.py \
  --run-dir /var/lib/quant-sosofl/phase_e_current \
  --profile directional_short_scale50_phase_e \
  --plan-gen trendshort_expiry_overlay \
  --plan-gen-cfg configs/trendshort_expiry_overlay_plan_gen.json
```

### 5. 安装 systemd unit/timer

```bash
sudo cp /opt/quant-sosofl/deploy/systemd/quant-sosofl-phasee-*.service /etc/systemd/system/
sudo cp /opt/quant-sosofl/deploy/systemd/quant-sosofl-phasee-*.timer /etc/systemd/system/
sudo systemctl daemon-reload
```

### 6. 启动 Phase E 常驻与定时巡检

```bash
sudo systemctl enable --now quant-sosofl-phasee-executor-loop.service
sudo systemctl enable --now quant-sosofl-phasee-daily-gate.timer
sudo systemctl enable --now quant-sosofl-phasee-daily-status.timer
sudo systemctl enable --now quant-sosofl-phasee-status-snapshot.timer
sudo systemctl enable --now quant-sosofl-phasee-capital-readiness.timer
sudo systemctl enable --now quant-sosofl-phasee-error-budget.timer
sudo systemctl enable --now quant-sosofl-phasee-weekly-profit-review.timer
sudo systemctl enable --now quant-sosofl-phasee-unattended-ops-check.timer
```

计划发布与策略刷新（二选一，避免并发）：
- 只做“发布计划”：启用 `quant-sosofl-phasee-plan-publish.timer`
- 做“筛选→锁参→发布”：启用 `quant-sosofl-phasee-strategy-refresh.timer`（推荐）

两者复用同一把锁（`plan_publish.systemd.lock`）确保互斥；但为了避免无意义的定时触发失败日志，建议只启用其中一个。

启用策略刷新（推荐）：
```bash
sudo systemctl disable --now quant-sosofl-phasee-plan-publish.timer || true
sudo systemctl enable --now quant-sosofl-phasee-strategy-refresh.timer
```

流水线控制面（推荐最终形态）：
- 启用 `quant-sosofl-phasee-pipeline-controller.timer` 后，建议禁用 `plan-publish.timer` 与 `strategy-refresh.timer`，由 controller 统一编排“筛选→锁参→发布→门禁→止血/升档”。
- controller 的 timer 周期应不大于 `configs/phase_e_artifact_contracts.json` 中 `pipeline_report/decision_bundle` 的 `max_age_sec`（默认 2 小时），否则会出现“证据周期性过期 → 合约失败 → decision_bundle NO_GO → oneclick_bundle 长期 NO_GO”。
```bash
sudo systemctl disable --now quant-sosofl-phasee-plan-publish.timer || true
sudo systemctl disable --now quant-sosofl-phasee-strategy-refresh.timer || true
sudo systemctl enable --now quant-sosofl-phasee-pipeline-controller.timer
```


流水线渐进式自动化（推荐开关顺序）：
1) 先启用 controller，但保持“只做决策不做危险动作”：
   - `configs/phase_e_pipeline_policy.json` 中保持 `actions.apply_upgrade=false`、`actions.apply_rollback=false`
   - 观察 `decision_bundle.json` 的 decision/action/reasons（最终口径）与 `pipeline_report.json` 的 steps（明细），以及 `alpha_canary_gate_report.json` 的集中度（top1/hhi）
2) 再打开“自动止血”（建议先做）：
   - 将 `actions.apply_rollback=true`，并确保环境里 `PHASEE_AUTO_ROLLBACK_ENABLED=1`
3) 最后才打开“自动升档”：
   - 将 `actions.apply_upgrade=true`，并确保 `capital_readiness_report.json.decision=ALLOW`（controller 会把它作为升档前置条件）

策略打磨阶段切换（research vs live）：
- controller 会从 `$OUTPUT_DIR/pipeline_state.json` 的 `stage` 读取阶段；缺省使用 `configs/phase_e_pipeline_policy.json.default_stage`。
- `RESEARCH`：更宽松筛选约束 + 默认不 publish（只生成报告/锁参证据，避免打扰线上执行）。
- `LIVE`：更严格筛选约束 + publish（进入线上资金期）。
推荐隔离：
- 强烈建议 `RESEARCH` 使用独立的 OUTPUT_DIR（例如 `/var/lib/quant-sosofl/phase_e_research`），避免与 LIVE 共享同一目录导致产物互相覆盖。
- RESEARCH 阶段默认禁用 pause_entries、禁用升档、禁用自动回滚与告警，确保不会对线上执行状态产生副作用。

阶段化门禁与升档：
- `RESEARCH` 会使用更宽松的 `alpha_canary_gate_policy_research.json`，并默认禁用升档（upgrade.enabled=false）。
- `LIVE` 会使用更严格的 `alpha_canary_gate_policy_live.json`，并允许按门禁与连续 GO 规则触发升档（仍需 `capital_readiness=ALLOW`）。
- `LIVE` 默认启用两条硬门槛：执行质量红线（exec_quality_redline）与成本红线（cost_deviation_redline），会体现在 pipeline_report 与告警摘要中。
切换到 RESEARCH：
```bash
python - << 'PY'
import json
from pathlib import Path
p=Path('/var/lib/quant-sosofl/phase_e_current/pipeline_state.json')
st=json.loads(p.read_text()) if p.exists() else {}
st['stage']='RESEARCH'
p.write_text(json.dumps(st,ensure_ascii=False,indent=2)+'\n')
print('WROTE',p)
PY
```
回到 LIVE：将 `stage` 改回 `LIVE` 或删除该字段即可。

### 7. 首轮验证（必须执行一次）

先确认常驻服务正常写盘：

```bash
sudo systemctl status quant-sosofl-phasee-executor-loop.service --no-pager
sudo ls -la /var/lib/quant-sosofl/phase_e_current | head
```

手工触发一次 daily_gate（不等 timer）：

```bash
sudo systemctl start quant-sosofl-phasee-daily-gate.service
sudo journalctl -u quant-sosofl-phasee-daily-gate.service -n 200 --no-pager
```

验证产物（至少满足）：
- `healthcheck.json`：`/var/lib/quant-sosofl/phase_e_current/healthcheck.json`
- `oms_state.json`：`/var/lib/quant-sosofl/phase_e_current/oms_state.json`
- `live_pnl_snapshot.jsonl`：至少 3 条
- `daily_reports/daily_summary_*.json` 存在
- `daily_reports/b_stage_summary_*.json` 存在（B 阶段日报摘要：m17 ok + 窗口 + 最后 critical + 风险/执行事件）

手工触发一次 strategy-refresh（不等 timer）：

```bash
sudo systemctl start quant-sosofl-phasee-strategy-refresh.service
sudo systemctl status quant-sosofl-phasee-strategy-refresh.service --no-pager -l | tail -n 120
```

验证产物（至少满足）：
- `strategy_refresh_report.json` 存在（成功/失败都会写；失败会带 `failed_step/reasons`）
- `pump_fade_gate_report.json` 存在且足够新鲜（默认 <=6h）
- `pump_fade_gate_eligible_whitelist.csv` 存在（AUTO whitelist）
- `universe_governance_report.json` 存在
- `strategy_screening_report.json` 存在
- 若 publish 成功：`execution_plan_latest.txt` 存在并指向当日计划

手工触发一次“升档资格自动结论”（不等 timer）：

```bash
OUT=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.phase_e_auto_conclude --output-dir "$OUT" --write-latest --write-alert
cat "$OUT/daily_reports/phase_e_auto_conclude_latest.json" | head -n 80
```

判定口径：
- `status=READY_TO_UPGRADE`：具备升档资格（仍建议再跑 `phase_e_auto_upgrade --dry-run` 做最终动作阻断）
- `status=HOLD_UPGRADE/INSUFFICIENT_DATA`：不升档，按 `reasons/refs` 排查补齐证据链

详细闭环说明与验收清单：
- `phase_e_strategy_refresh_runbook.md`
- `phase_e_strategy_refresh_acceptance_checklist.md`

### 8. 回滚（紧急）

```bash
sudo systemctl disable --now quant-sosofl-phasee-daily-gate.timer || true
sudo systemctl disable --now quant-sosofl-phasee-executor-loop.service || true
```

### 8.2 回退到 A 档（不停止服务）

用于 B 档执行期的“止血回退”（不关停服务，只禁止执行）：

```bash
sudo sed -i 's|^CONFIRM_EXECUTE_PLAN=.*|CONFIRM_EXECUTE_PLAN=0|g' /etc/quant-sosofl/env.phase_e
sudo systemctl restart quant-sosofl-phasee-executor-loop.service
```

切回 B 档（恢复执行）：

```bash
sudo sed -i 's|^CONFIRM_EXECUTE_PLAN=.*|CONFIRM_EXECUTE_PLAN=1|g' /etc/quant-sosofl/env.phase_e
sudo systemctl restart quant-sosofl-phasee-executor-loop.service
```

### 8.3 自动回退到 A 档（可选，推荐无人值守）

auto_remediate 会自动进入 pause_entries（止血），但它不会修改 `CONFIRM_EXECUTE_PLAN`。如果希望“出现 CRITICAL/HALT 时自动把 B 档回退到 A 档（CONFIRM_EXECUTE_PLAN=0）”，可启用 Phase E auto-rollback timer：

```bash
sudo cp /opt/quant-sosofl/deploy/systemd/quant-sosofl-phasee-auto-rollback.service /etc/systemd/system/
sudo cp /opt/quant-sosofl/deploy/systemd/quant-sosofl-phasee-auto-rollback.timer /etc/systemd/system/
sudo systemctl daemon-reload

sudo sed -i 's|^PHASEE_AUTO_ROLLBACK_ENABLED=.*|PHASEE_AUTO_ROLLBACK_ENABLED=1|g' /etc/quant-sosofl/env.phase_e
sudo systemctl enable --now quant-sosofl-phasee-auto-rollback.timer
sudo systemctl list-timers --all | grep phasee-auto-rollback || true
```

禁用自动回退：

```bash
sudo sed -i 's|^PHASEE_AUTO_ROLLBACK_ENABLED=.*|PHASEE_AUTO_ROLLBACK_ENABLED=0|g' /etc/quant-sosofl/env.phase_e
sudo systemctl disable --now quant-sosofl-phasee-auto-rollback.timer || true
```

### 8.5 告警推送（推荐固化）

默认 Phase E 已将 NO-GO 写入 `OUTPUT_DIR/alerts.jsonl`。为了无人值守，需要把 `alerts.jsonl` 增量推送到通知渠道。

本仓库提供增量 notifier：`tools/telegram_notifier.py`，支持：
- Telegram：`TELEGRAM_BOT_TOKEN_FILE` + `TELEGRAM_CHAT_ID`
- Webhook：`ALERT_WEBHOOK_URL`（可选 provider）
- Server 酱：`ALERT_SERVERCHAN_SENDKEY_FILE`
- SMTP 邮件：`SMTP_HOST/SMTP_PORT/SMTP_FROM/SMTP_TO/SMTP_PASSWORD_FILE`

安装 notifier（systemd timer，每分钟扫描一次新告警）：

```bash
sudo cp /opt/quant-sosofl/deploy/env.alerts_phase_e.example /etc/quant-sosofl/env.alerts_phase_e
sudo mkdir -p /etc/quant-sosofl/secrets
sudo chmod 700 /etc/quant-sosofl/secrets

sudo cp /opt/quant-sosofl/deploy/systemd/quant-sosofl-phasee-alert-notifier.service /etc/systemd/system/
sudo cp /opt/quant-sosofl/deploy/systemd/quant-sosofl-phasee-alert-notifier.timer /etc/systemd/system/
sudo systemctl daemon-reload
```

配置 SMTP 邮件（示例）：

```bash
sudo sed -i 's|^ALERT_NOTIFY_ENABLED=.*|ALERT_NOTIFY_ENABLED=1|g' /etc/quant-sosofl/env.alerts_phase_e
sudo sed -i 's|^ALERT_NOTIFY_CHANNEL=.*|ALERT_NOTIFY_CHANNEL=email|g' /etc/quant-sosofl/env.alerts_phase_e

sudo sed -i 's|^SMTP_HOST=.*|SMTP_HOST=<YOUR_SMTP_HOST>|g' /etc/quant-sosofl/env.alerts_phase_e
sudo sed -i 's|^SMTP_PORT=.*|SMTP_PORT=587|g' /etc/quant-sosofl/env.alerts_phase_e
sudo sed -i 's|^SMTP_USE_TLS=.*|SMTP_USE_TLS=1|g' /etc/quant-sosofl/env.alerts_phase_e
sudo sed -i 's|^SMTP_USE_SSL=.*|SMTP_USE_SSL=0|g' /etc/quant-sosofl/env.alerts_phase_e
sudo sed -i 's|^SMTP_USER=.*|SMTP_USER=<YOUR_SMTP_USER>|g' /etc/quant-sosofl/env.alerts_phase_e
sudo sed -i 's|^SMTP_FROM=.*|SMTP_FROM=<FROM_EMAIL>|g' /etc/quant-sosofl/env.alerts_phase_e
sudo sed -i 's|^SMTP_TO=.*|SMTP_TO=<TO_EMAIL>|g' /etc/quant-sosofl/env.alerts_phase_e

sudo sh -lc "printf '%s\n' '<YOUR_SMTP_PASSWORD>' > /etc/quant-sosofl/secrets/smtp_password"
sudo chmod 600 /etc/quant-sosofl/secrets/smtp_password
```

启用 notifier：

```bash
sudo systemctl enable --now quant-sosofl-phasee-alert-notifier.timer
sudo systemctl list-timers --all | grep phasee-alert || true
```

如果希望 daily_gate 的 NO-GO（`kind=phase_e_daily_gate status=FAIL`）也能推送，请把告警最小级别调到 WARNING：

```bash
sudo sed -i 's|^ALERT_NOTIFY_MIN_SEVERITY=.*|ALERT_NOTIFY_MIN_SEVERITY=WARNING|g' /etc/quant-sosofl/env.alerts_phase_e
sudo systemctl restart quant-sosofl-phasee-alert-notifier.service || true
```

### 8.6 自动止血（推荐）

本仓库提供 auto_remediate（基于产物与风险事件自动 pause_entries），用于无人值守时的“先止血再排查”：

```bash
sudo cp /opt/quant-sosofl/deploy/systemd/quant-sosofl-auto-remediate.service /etc/systemd/system/
sudo cp /opt/quant-sosofl/deploy/systemd/quant-sosofl-auto-remediate.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now quant-sosofl-auto-remediate.timer
sudo systemctl list-timers --all | grep auto-remediate || true
```

### 9. 常见故障速查

- daily_gate 失败但不想 SSH 翻太多日志：优先看 `OUTPUT_DIR/daily_reports/*_YYYYMMDD.log` 与 `OUTPUT_DIR/daily_reports/daily_summary_YYYYMMDD.json`
- precheck FAIL：先确认 executor_loop 是否仍在推进 `healthcheck.json` 与 `live_pnl_snapshot.jsonl`
- gate NO-GO：优先定位是哪一步失败（beta_scan / apply_plan / m5_exec_quality_report / production_gate），各步均有独立 log

### 10. B→C 门禁草案（预告）

本仓库提供 B→C 的门禁草案（m18），用于把“连续 48h B 档运行 + m17 ok + CRITICAL=0 + HALT=0 + M9 执行质量 + 盈利性(M14)”固化为一次可复现的检查：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.m18_b_to_c_gate \
  --output-dir /var/lib/quant-sosofl/phase_e_current \
  --cfg /opt/quant-sosofl/configs/m18_b_to_c_acceptance_rolling48.json
```

### 10.1 B→C 双线分离（推荐）

如果当前阶段目标是“先验证框架稳定性（不验证策略盈利）”，建议把 B→C 拆成两条线：

稳定性线（里程碑签字：框架稳定）：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.m18_b_to_c_gate \
  --output-dir /var/lib/quant-sosofl/phase_e_current \
  --cfg /opt/quant-sosofl/configs/m18_b_to_c_stability_rolling48.json
```

盈利性线（里程碑签字：策略盈利验证）：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.m18_b_to_c_gate \
  --output-dir /var/lib/quant-sosofl/phase_e_current \
  --cfg /opt/quant-sosofl/configs/m18_b_to_c_profitability_7d.json
```

### 10.2 3 天软门禁（观测用，非阻断）

如果希望在第 3 天就拿到“是否需要关注”的早期信号，可启用 soft gate（不影响执行，不会自动回退，只用于写报告与发 WARNING 告警）：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.phase_e_profitability_soft_gate \
  --output-dir /var/lib/quant-sosofl/phase_e_current \
  --days 3 \
  --min-sum-net-income 0 \
  --require-no-halt \
  --alert-on-fail
```

systemd 定时（每天 09:10）：

```bash
sudo cp /opt/quant-sosofl/deploy/systemd/quant-sosofl-phasee-profitability-soft-gate.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now quant-sosofl-phasee-profitability-soft-gate.timer
```
