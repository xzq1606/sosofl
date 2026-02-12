# Phase E：TESTNET 切换与回滚 Runbook

目标：在不放大风险的前提下，把系统从“框架空转（DRY_RUN）”推进到“testnet 真实成交（可验收盈利性）”，并提供可执行的检查清单、观测命令与故障处置表。

## 基线假设

- OUTPUT_DIR：`/var/lib/quant-sosofl/phase_e_current`
- env：`/etc/quant-sosofl/env.phase_e`
- 常驻服务：`quant-sosofl-phasee-executor-loop.service`
- 关键开关：
  - `BINANCE_TESTNET=1`
  - `EXECUTOR_MODE=DRY_RUN` / `LIVE_TESTNET`
  - `CONFIRM_EXECUTE_PLAN=0/1`
  - `BINANCE_TESTNET_BASE_URL=https://testnet.binancefuture.com`（可选覆盖；用于显式固定 testnet 域名）
  - `USE_ALGO_STOP=0/1`（非 testnet 时用于强制走 Algo conditional STOP；testnet 下默认已走 algo stop）
- 自动回退：`PHASEE_AUTO_ROLLBACK_ENABLED=1`（建议保持）

## Phase E pipeline：TESTNET stage（软门禁说明）

- 当 `BINANCE_TESTNET=1` 且 `configs/phase_e_pipeline_policy.json` 中存在 `stages.TESTNET` 时，Phase E pipeline 会优先使用 TESTNET stage
- TESTNET stage 的核心含义：仍生成 gate 报告，但将部分 gate 设为 `enforce=false`（不再把 NO_GO 计入 pipeline reasons，从而避免 testnet 因 low-sample/only-reduce 等噪声长期卡死）
- 如需“更严格的 testnet 验收”，不要改代码：直接把 `stages.TESTNET` 里对应 gate 的 `enforce` 逐项打开即可

## capital_readiness：TESTNET 依赖预算 vs 内部预算（口径说明）

背景：testnet 早期会遭遇交易所/网络抖动，若把所有 `ONLY_REDUCE` 事件都当作“资本就绪失败”，会导致长期 `BLOCK`，无法推进到“稳定产样本→再升档”的阶段。

本仓库采用分层口径（以产物为准）：
- 依赖类（Dependency）：connectivity_failed / probe timeout / API 失败等外部原因 —— 必须统计与告警，但不应直接代表“内部执行缺陷”
- 内部类（Internal）：止损缺失、止损/执行兼容性错误、重复 client id、对账异常、HALT 等 —— 必须 fail-closed

证据产物：
- `$OUTPUT_DIR/capital_readiness_report.json`：关注 `risk.internal_only_reduce_events` 与 `risk.dependency_only_reduce_events` 以及 `top_reasons/top_dependency_reasons`
- 长期治理说明：`phase_e_dependency_budget.md`

## A->B gate（m17）在 testnet 的口径

背景：m17（A->B）用于判断“是否允许从 A 推进到 B”（或从“可运行”推进到“可升档/可放量”）。testnet 早期常见噪声包括 ops_pause/only-reduce 与低样本日，建议用更贴近“链路稳定性”的口径做验收。

推荐做法：
- 使用 testnet 专用配置：`configs/m17_a_to_b_acceptance_rolling48_testnet.json`
- 在服务器 env 固化指针：`/etc/quant-sosofl/env.phase_e` 设置 `M17_CFG=/opt/quant-sosofl/configs/m17_a_to_b_acceptance_rolling48_testnet.json`

判定要点（建议作为 testnet 进入 Step2 的先决条件之一）：
- 滚动窗口：rolling 48h（而不是自然日）
- 允许出现少量 only-reduce，但忽略 `ops_pause` 前缀类原因（避免把人为止血噪声当作策略失败）
- 要求 recent gate OK（避免历史故障长期拖累）

## 飞行前检查（切换前 checklist）

- systemd：executor-loop / daily-gate.timer / strategy-refresh.timer / daily-status.timer / alert-notifier.timer / auto-rollback.timer / profitability-soft-gate.timer 全部 active
- 产物新鲜：`healthcheck.json` / `executor_events.jsonl` 持续推进
- 风控基线：risk_mode=NORMAL、pause_entries=False
- 门禁：稳定性线 m18 GO（`m18_b_to_c_stability_rolling48.json`）

补充：策略刷新闭环验收见：
- `phase_e_strategy_refresh_runbook.md`
- `phase_e_strategy_refresh_acceptance_checklist.md`

## Step 0：交易前自检（不下单）

建议先跑私有 API 探针、时间同步与限频自检（不需要任何交易权限提升）。

## Step 1：非 DRY_RUN 空跑 1 小时（不下单）

目的：验证非 DRY_RUN 路径、事件与产物链路均正常，但不触发真实下单。

```bash
sudo sed -i 's|^BINANCE_TESTNET=.*|BINANCE_TESTNET=1|g' /etc/quant-sosofl/env.phase_e
sudo sed -i 's|^EXECUTOR_MODE=.*|EXECUTOR_MODE=LIVE_TESTNET|g' /etc/quant-sosofl/env.phase_e
sudo sed -i 's|^CONFIRM_EXECUTE_PLAN=.*|CONFIRM_EXECUTE_PLAN=0|g' /etc/quant-sosofl/env.phase_e
sudo systemctl restart quant-sosofl-phasee-executor-loop.service
```

**时间约束**：至少连续 **1 小时**满足 Step1 GO 条件，才允许进入 Step2。

Step1 GO 条件（全部满足）：
- `healthcheck.json` 新鲜（ts 在分钟级推进）
- `alerts.jsonl` 无 CRITICAL
- `risk_events.jsonl` 无 HALT，risk_mode=NORMAL
- M9 执行质量 PASS（无 ORDER_ERROR）

## Step 2：打开确认执行（testnet 真实成交）

目的：进入盈利性 Day0，让系统产生可对账的费用/资金费/净收益与订单最终态。

```bash
sudo sed -i 's|^CONFIRM_EXECUTE_PLAN=.*|CONFIRM_EXECUTE_PLAN=1|g' /etc/quant-sosofl/env.phase_e
sudo systemctl restart quant-sosofl-phasee-executor-loop.service
```

值守建议：
- 启动后首 **15 分钟**人工值守
- 启动后 **1 小时** 与 **4 小时** 各做一次状态快照（见“观测命令集”）

Day0 触发（任一满足即认为盈利性计时开始）：
- `executor_events.jsonl` 出现订单最终态事件（如 `ORDER_FINAL_STATE`）
- `live_pnl_snapshot.jsonl` 出现非零 `fees/funding/net_income`
- `daily_status.json` attribution 中 `fees/funding/net_income/realized_pnl` 任一非零

一键 Day0 验收（推荐首日每 15–60 分钟跑一次）：

```bash
OUT=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.oneclick_day0 --output-dir "$OUT"
```

一键 Stop/条件单链路验收（推荐与 Day0 同频率）：

```bash
OUT=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.oneclick_stop --output-dir "$OUT"
```

## 一键回滚（强制止损）

```bash
sudo sed -i 's|^CONFIRM_EXECUTE_PLAN=.*|CONFIRM_EXECUTE_PLAN=0|g' /etc/quant-sosofl/env.phase_e
sudo sed -i 's|^EXECUTOR_MODE=.*|EXECUTOR_MODE=DRY_RUN|g' /etc/quant-sosofl/env.phase_e
sudo systemctl restart quant-sosofl-phasee-executor-loop.service
```

## 故障场景 → 处置映射表

| 场景 | 识别信号 | 动作 | 备注 |
|---|---|---|---|
| ORDER_ERROR ≥ 3（首日） | `executor_events.jsonl` / m9 统计 | 立即回滚到 DRY_RUN | 紧急熔断 |
| 触发 HALT | `risk_events.jsonl` new_mode=HALT | 立即回滚到 DRY_RUN | 紧急熔断 |
| 出现 -4120（STOP 端点不兼容） | `executor_events.jsonl` 的 `ORDER_ERROR/BINANCE_CALL_FAILED` 报文包含 `-4120` | 先止血（确认 `pause_entries=true` 时不要强行解封），修复 stop 链路后复跑 `oneclick_stop` 与 `production_gate` | 修复后应看到 `STOP_SENT order_ok=true`（algo），且 `oneclick_stop=STOP_READY` |
| pause_entries=true 且持续不恢复 | `healthcheck.json` 中 `pause_entries=true`，`ops_state.json` 中 reason 常见为 `phase_e_pipeline_no_go` | 先跑 `production_gate`，确认 GO 后执行 `ops_pause off` | 解封前先证据 |
| time skew | alerts/risk policy 指示 | 回滚到 DRY_RUN | 避免时间戳类误单 |
| recon_error | 对账异常告警 | 回滚到 DRY_RUN | 先修复数据一致性 |
| API timeout / 5xx | 多次失败告警 | 暂停/回滚视严重度 | 避免放大故障 |

## 观测命令集（首日）

```bash
OUT=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.phase_e_status_snapshot --output-dir $OUT --window-minutes 60 --write-file
tail -n 50 $OUT/alerts.jsonl
tail -n 50 $OUT/risk_events.jsonl
tail -n 200 $OUT/executor_events.jsonl | egrep 'ORDER|ERROR|HALT|STOP|INCOME|PNL' || true
tail -n 3 $OUT/live_pnl_snapshot.jsonl || true
cat $OUT/healthcheck.json | head -n 60
```

门禁检查：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.directional_exec_quality_daily --output-dir $OUT --date $(date +%Y%m%d)
/opt/quant-sosofl/.venv/bin/python -m tools.m18_b_to_c_gate --output-dir $OUT --cfg /opt/quant-sosofl/configs/m18_b_to_c_stability_rolling48.json
```

## 可选：15 分钟自动快照（推荐首日开启）

```bash
sudo cp /opt/quant-sosofl/deploy/systemd/quant-sosofl-phasee-status-snapshot.* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now quant-sosofl-phasee-status-snapshot.timer
sudo systemctl list-timers --all | grep phasee-status-snapshot || true
```

## TESTNET 数据归档与主网隔离（跑通后建议执行）

目标：保留 testnet 的“链路跑通证据”用于回溯/审计，同时避免任何 testnet 统计口径污染未来主网。

原则：
- 不建议直接删除：先隔离归档；删除仅作为磁盘压力下的二次清理动作。
- 主网启动时使用全新的 OUTPUT_DIR（建议主网与 testnet 两套目录完全隔离）。

### Step A：归档前准备（避免写入竞争）

```bash
sudo systemctl stop quant-sosofl-phasee-executor-loop.service || true
sudo systemctl stop quant-sosofl-phasee-*.timer || true
```

### Step B：一键归档（默认 dry-run；带 --apply 才执行）

```bash
OUT=/var/lib/quant-sosofl/phase_e_current
ARCH=/var/lib/quant-sosofl/archives
cd /opt/quant-sosofl
PYTHONPATH=/opt/quant-sosofl /opt/quant-sosofl/.venv/bin/python -m tools.phase_e_archive_output_dir \
  --output-dir "$OUT" \
  --archive-root "$ARCH" \
  --label testnet \
  --mode archive \
  --rotate-events --rotate-compress \
  --format json
```

执行（apply）：

```bash
OUT=/var/lib/quant-sosofl/phase_e_current
ARCH=/var/lib/quant-sosofl/archives
cd /opt/quant-sosofl
PYTHONPATH=/opt/quant-sosofl /opt/quant-sosofl/.venv/bin/python -m tools.phase_e_archive_output_dir \
  --output-dir "$OUT" \
  --archive-root "$ARCH" \
  --label testnet \
  --mode archive \
  --rotate-events --rotate-compress \
  --apply \
  --format json
```

产物：
- 归档目录下会生成 `archive_meta.json`（记录 run_id/stage、证据包路径、轮转结果与移动信息）。
- `pack_phasee_evidence` 会生成 `evidence_packs/phasee_evidence_<ts>.tar.gz`（随归档目录一起移动）。

### Step C：切主网（隔离输出目录）

建议主网使用新的输出目录（示例）：

```bash
sudo mkdir -p /var/lib/quant-sosofl/phase_e_mainnet_current
sudo chown -R root:root /var/lib/quant-sosofl/phase_e_mainnet_current
```

然后在 `/etc/quant-sosofl/env.phase_e` 中切换到主网配置，并把 OUTPUT_DIR 指向新的目录（如果你们用 OUTPUT_DIR 环境变量/配置项）。

### Step D：恢复定时器与常驻服务

```bash
sudo systemctl daemon-reload || true
sudo systemctl start quant-sosofl-phasee-executor-loop.service || true
sudo systemctl start quant-sosofl-phasee-*.timer || true
```
