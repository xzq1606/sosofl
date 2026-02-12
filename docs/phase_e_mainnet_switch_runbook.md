# 主网切换 Runbook（Phase E）

目标：从测试网平滑切到币安合约主网，并在“可回滚、可验收”的约束下逐步放量。

参考：
- 测试网运行： [phase_e_testnet_runbook.md](file:///e:/quant-sosofl/docs/phase_e_testnet_runbook.md)
- 放量与门禁： [phase_e_rollout_runbook.md](file:///e:/quant-sosofl/docs/phase_e_rollout_runbook.md)
- 生产链路 SOP： [production_chain_sop.md](file:///e:/quant-sosofl/docs/production_chain_sop.md)
- 主网 canary 验收 SOP： [phase_e_mainnet_canary_acceptance_sop.md](file:///e:/quant-sosofl/docs/phase_e_mainnet_canary_acceptance_sop.md)

## 0. 基本原则

- 任何阶段都以 `OUTPUT_DIR` 产物验收，不以“感觉”验收。
- 任何会让真实下单生效的动作，都必须先把风险上限收紧到 canary 级。
- 出现对账异常、风控进入 HALT/ONLY_REDUCE、执行质量红线触发时，优先止血再排障。

## M0：主网 dry-run（不成交，只验证主网环境）

### M0.1 目标

- 证明：主网私有 API 权限、时间戳、限频、对账链路都 OK，并且不会因主网环境切换触发 ONLY_REDUCE/HALT。

### M0.2 必要环境变量（示例）

- `BINANCE_TESTNET=0`
- `EXECUTOR_MODE=LIVE`
- `APPLY_EXECUTION_PLAN=1`
- `CONFIRM_EXECUTE_PLAN=0`（保持 dry-run）
- `RISK_POLICY_PATH=<低档位 risk policy>`
- `MAX_TOTAL_NOTIONAL=<canary 上限>`

说明：
- `CONFIRM_EXECUTE_PLAN=0` 时，执行循环会强制 `tools.execute_plan --dry-run`（见 [run_executor.py](file:///e:/quant-sosofl/run_executor.py#L955-L986)），因此不会真实成交。

推荐做法（减少手工改 env）：
- 使用 profile 作为一组 env 的单一来源，再把 profile.env 写入 `/etc/quant-sosofl/env.phase_e`
- M0 可用 profile：`mainnet_dryrun`（配置文件：`configs/profiles/mainnet_dryrun.json`）
- M1 可用 profile：`mainnet_canary_live`（配置文件：`configs/profiles/mainnet_canary_live.json`）
- 入口工具：`python -m tools.phase_e_apply_env_profile --profile mainnet_dryrun --env-path /etc/quant-sosofl/env.phase_e`
- 工具实现： [phase_e_apply_env_profile.py](file:///e:/quant-sosofl/tools/phase_e_apply_env_profile.py)

### M0.3 验收证据（必须全部 PASS）

- `healthcheck.json`：private probe OK、时间偏差在可接受范围
- `risk_events.jsonl`：窗口内 `new_mode` 保持 NORMAL（reason=ok）
- `reconciliation_report.jsonl`：severity=OK
- `executor_events.jsonl`：无连续 FAIL/ERROR
- `production_gate_report.json`：GO 且 failed 为空

## M1：主网 canary（极小风险上限，真实成交）

### M1.1 目标

- 以极小风险预算跑出真实成交证据链（订单、持仓、对账、费用），并证明风控稳定。

### M1.2 最小风险配置建议（默认）

- 标的数：1–2（优先主流高流动性）
- `MAX_TOTAL_NOTIONAL`：从极小值起步（例如 1k 级），确认稳定后再逐档加
- `RISK_POLICY_PATH`：使用对应低档位策略（如 `risk_policy_rollout_100/300/800` 等）

### M1.3 让真实成交生效的开关

- 把 `CONFIRM_EXECUTE_PLAN=1`（或 `CONFIRM_LIVE=1`）打开
- 验收：`executor_events.jsonl` 的 `PLAN_EXECUTOR_RUN.cmd` 不含 `--dry-run`

### M1.4 验收证据（闭环）

- `executor_events.jsonl`：存在真实执行（非 dry-run）且无大量错误
- `oms_state.json`：positions_count/total_notional 有变化
- `live_pnl_snapshot.jsonl`/`live_pnl_daily.csv`：能复盘净收益与费用
- `reconciliation_report.jsonl`：仍为 OK
- `risk_events.jsonl`：不频繁 ONLY_REDUCE/HALT

## M2：放量到目标规模（证据链驱动）

### M2.1 放量原则

- 一次只升 1 个档位；每档位至少满足：连续 gate GO + 最小 soak + 对账 OK + 执行质量不过红线。
- 当 `pause_entries=true` 或 `risk_mode!=NORMAL` 时必须冻结放量；自动升档也必须被阻断（见 [phase_e_auto_upgrade.py](file:///e:/quant-sosofl/tools/phase_e_auto_upgrade.py#L672-L699)）。

### M2.2 证据链

- `acceptance_runs/<run_id>/production_gate_report.json`
- `phase_e_auto_upgrade_state.json`
- `status_snapshot.json`（单页汇总）
- `decision_bundle.json`（最终口径：decision/action/reasons/suggested_actions/refs）
- `error_budget_report.json` / `capital_readiness_report.json` / `pipeline_report.json`（明细证据）

## 回滚与止血

- 止血（禁止新增风险敞口）：`python -m tools.ops_pause on`（见 [ops_pause.py](file:///e:/quant-sosofl/tools/ops_pause.py)）
- 恢复开仓：`python -m tools.ops_pause off`
- 若对账或执行质量持续异常：优先回退到上一个档位（risk_policy/profile），再恢复执行循环。

## 无人值守前置（建议在 M0 之前完成）

- notifier timer 处于 active，告警能送达（email/telegram/webhook 任一）
- auto_remediate timer 处于 active，避免 pause 锁死无人解（逻辑见 [auto_remediate.py](file:///e:/quant-sosofl/tools/auto_remediate.py#L208-L248)）
