# 主网 Canary 验收 SOP（Phase E / M1）

目标：在主网以极小风险预算完成一次真实成交闭环，并留存可审计证据链；异常时能一键止血与回滚。

## 0. 关键约束

- 只用 profile 切换环境；不手改 `/etc/quant-sosofl/env.phase_e`
- 主网与测试网必须使用不同 `OUTPUT_DIR`，避免产物互相覆盖导致门禁误判
- 未明确授权前，`CONFIRM_EXECUTE_PLAN=0`（或 `CONFIRM_LIVE=0`）

## 1. M0→M1 切换顺序（建议）

### 1.1 M0：主网 dry-run 预热（不成交）

- profile：`mainnet_dryrun`
- 验收：`production_gate_report.json` 的 `ok=true`，且 `executor_events.jsonl` 中 `PLAN_EXECUTOR_RUN.cmd` 含 `--dry-run`

证据链位置：
- `OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_mainnet_dryrun`
- `acceptance_runs/<run_id>/production_gate_report.json`
- `snapshots/status_snapshot_latest.json`
- `healthcheck.json` / `reconciliation_report.jsonl` / `risk_events.jsonl` / `executor_events.jsonl`
- 自愈/通知心跳：`/var/lib/quant-sosofl/phase_e_state/auto_remediate_state.json` 与 `/var/lib/quant-sosofl/phase_e_state/telegram_notifier_state.json`（或 `PHASEE_STATE_DIR`）

### 1.2 M1：主网 canary live（真实成交）

- profile：`mainnet_canary_live`
- 推荐标的：1 个（BTCUSDT 或 ETHUSDT）
- 风险上限：从极小值起步（当前 profile 默认 `MAX_TOTAL_NOTIONAL=50`）

验收重点：
- `executor_events.jsonl` 的 `PLAN_EXECUTOR_RUN.cmd` **不含** `--dry-run`
- `oms_state.json` 的 `execution_plan_apply.dry_run=false`
- `oms_state.json` 的 `positions_count/total_notional` 有变化且不超 cap

## 2. 验收清单（必须全 PASS）

### 2.1 风控与止血状态

- `healthcheck.json`：`pause_entries=false`
- `risk_events.jsonl`：窗口内不出现 HALT；ONLY_REDUCE 允许偶发但不得持续

### 2.2 私有 API 与对账

- `healthcheck.json`：private probe OK（`api.probe.ok=true`）
- `reconciliation_report.jsonl`：最新 `severity=OK`

### 2.3 执行与成交闭环

- `executor_events.jsonl`：出现真实执行（非 dry-run），且无大量 `ORDER_ERROR`
- `oms_state.json`：`execution_plan_apply` 有更新，且 `actions>0`（至少一次下单尝试）
- `execute_plan_result.json`：存在且 `dry_run=false`
- `m5_exec_quality_report.json`：存在

### 2.4 生产门禁证据

- `acceptance_runs/<run_id>/production_gate_report.json`：`ok=true` 且 `failed=[]`
- `snapshots/status_snapshot_latest.json`：`production_gate_last.ok=true`
- 可选加严（准升档）：要求最近连续 N 次 `production_gate` 均为 GO
  - 开启：`REQUIRE_M20=1`
  - 配置：`M20_MIN_GO`（默认 3）、`M20_LOOKBACK`（默认 20）

## 3. 回滚与止血 SOP

### 3.1 一键止血（禁止新增风险敞口）

- 执行：`python -m tools.ops_pause on`
- 验收：`healthcheck.json.pause_entries=true`，`oms_state.json.pause_entries=true`

### 3.2 回滚到测试网（或回退到更低档位）

推荐回滚目标：
- `testnet_canary_live`

回滚验收（必须同时满足）：
- `/etc/quant-sosofl/env.phase_e`：`BINANCE_TESTNET=1` 且 `BINANCE_SECRETS_FILE=/etc/quant-sosofl/binance.json`
- `healthcheck.json`：`connectivity.testnet=true` 且 private probe OK
- `OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current` 正常持续产物

## 4. 产物归档（验收包）

建议把以下目录整体打包归档：
- `acceptance_runs/<run_id>/`
- `snapshots/`
- `healthcheck.json` / `oms_state.json` / `risk_events.jsonl` / `executor_events.jsonl`
- `execute_plan_result.json` / `m5_exec_quality_report.json`
- `auto_remediate_state.json` / `telegram_notifier_state.json`（优先取 `PHASEE_STATE_DIR`/`/var/lib/quant-sosofl/phase_e_state` 版本）
