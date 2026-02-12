# 主网升档 SOP：rollout_0（dryrun）→ rollout_100（100 USDT 试水）

适用场景：已经完成 Phase Gate 的 24h 稳态验证，并且 `verdict=GO && can_upgrade=true`，准备从 “不追求成交（dryrun）” 升到 “100 USDT 小额试水”。

## 1. 升档前置条件（必须满足）

- `OUTPUT_DIR/phase_gate_latest.json`：
  - `verdict == "GO"`
  - `can_upgrade == true`
  - `blockers` 为空
- 过去至少 1 个小时：`healthcheck.json` / `reconciliation_report.jsonl` 没有持续性的 `HALT` 或高频 `ONLY_REDUCE`
- `OUTPUT_DIR` 不变（升档期间禁止切换输出目录，否则证据链断裂）

## 2. 100 档配置清单（四件套）

参考放量阶梯表：[mainnet_rollout_ladder.md](file:///e:/quant-sosofl/docs/mainnet_rollout_ladder.md#L16-L23)

- Pipeline Config：`configs/daily_pipeline_mainnet_rollout_100.json`
- Strategy Allocation：`configs/strategy_allocations/mainnet_rollout_100.json`
- Gate Profile：`configs/profiles/rollout_100.json`
- Risk Policy：`configs/risk_policies/risk_policy_rollout_100.json`

## 3. 升档操作（建议顺序）

### 3.1 先“止血但不断链”

推荐先把系统切到“只减仓/暂停开仓”状态，而不是停进程，让快照、对账、健康检查继续产生产物，避免门禁证据窗口中断。

### 3.2 更新服务器运行环境（/etc/quant-sosofl/env.mainnet）

systemd 主网统一从 `/etc/quant-sosofl/env.mainnet` 注入运行参数（见 [systemd README](file:///e:/quant-sosofl/deploy/systemd/README.md#L14-L25) 与 [phase_gate service](file:///e:/quant-sosofl/deploy/systemd/quant-sosofl-mainnet-phase-gate.service#L6-L19)）。

建议在 `env.mainnet` 同步切换以下关键项：

- `PIPELINE_CONFIG=configs/daily_pipeline_mainnet_rollout_100.json`
- `RISK_POLICY_PATH=configs/risk_policies/risk_policy_rollout_100.json`
- `ACCEPTANCE_PROFILE=rollout_100`

若 100 档要开始真实成交，还需确认：

- `EXECUTOR_MODE=live`
- `APPLY_EXECUTION_PLAN=1`
- `CONFIRM_EXECUTE_PLAN=1`
- `ALLOW_MAINNET_LIVE=1`
- `BINANCE_SECRETS_FILE=/etc/quant-sosofl/binance_mainnet.json`

### 3.3 生成 100 档执行计划并核对

- 用 100 档 pipeline 生成新的 `execution_plan_YYYYMMDD.csv`
- 核对：
  - `Capital/Leverage/TargetNotional` 约束符合 100 档预期
  - `max_positions` 仍是单标的试水

### 3.4 跑一次生产门禁（用 100 profile）

执行：

- `python tools/production_gate.py --profile rollout_100`

目标：

- 确认 `RISK_POLICY_PATH`、风控字段、健康检查等一致，并在产物中留痕（包含 `policy_hash` 等）

### 3.5 重启相关 systemd 单元并恢复开仓

建议最小范围重启（以你们当前部署为准）：

- `quant-sosofl-mainnet-daily-pipeline.timer`（确保后续按 100 档出计划）
- `quant-sosofl-mainnet-executor-loop.service`（确保 executor 读取新 env）

最后解除“只减仓/暂停开仓”，进入 100 档试水。

## 4. 升档后观察点（头 4–8 小时）

- `phase_gate_latest.json`：应持续 `GO` 或 `OBSERVE` 且原因可解释
- `healthcheck.json`：`policy_hash` 存在；时间偏差字段正常
- `execute_plan_result.json`：无 order error、无 timeout、无 missing_stop
- `m5_exec_quality_report.json`：滑点/撤单率不恶化
- `reconciliation_report.jsonl`：severity 持续 OK

## 5. 回滚（必须能执行）

- 立即止血：ONLY_REDUCE / 暂停开仓
- 回滚配置：
  - `PIPELINE_CONFIG` 切回 dryrun 档位
  - `RISK_POLICY_PATH` 切回上一档
  - 不切 `OUTPUT_DIR`
- 等稳定后再决定是否重新升档

