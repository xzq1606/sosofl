# Phase E 执行分工手册（开发 / 运维 / 风控）

目标：用最少沟通成本把“真实成交闭环 → 24h 稳定 → 无人值守 → 主网切换 → 放量”跑成可验收流程。

统一原则：所有结论都以 `OUTPUT_DIR` 产物为准。

参考：
- 测试网真实成交闭环： [phase_e_testnet_trade_acceptance_checklist.md](file:///e:/quant-sosofl/docs/phase_e_testnet_trade_acceptance_checklist.md)
- 主网切换： [phase_e_mainnet_switch_runbook.md](file:///e:/quant-sosofl/docs/phase_e_mainnet_switch_runbook.md)

## 角色：运维（Owner）

关注点：systemd 在线、环境文件正确、无人值守链路在线、止血与回滚。

### 运维最小日常巡检（每次变更后必做）

- `status_snapshot.json`：`pause_entries=false`、`risk_mode=NORMAL`、`orders_count` 在增长
- `production_gate_report.json`：最近一次 `ok=true` 且 `failed=[]`
- `ops_state.json`：无残留止血锁

### 配置切换（推荐用 profile 写 env，避免手工改）

- 工具： [phase_e_apply_env_profile.py](file:///e:/quant-sosofl/tools/phase_e_apply_env_profile.py)
- 典型 profiles：
  - 测试网真实成交：`testnet_canary_live`（[testnet_canary_live.json](file:///e:/quant-sosofl/configs/profiles/testnet_canary_live.json)）
  - 主网 dry-run：`mainnet_dryrun`（[mainnet_dryrun.json](file:///e:/quant-sosofl/configs/profiles/mainnet_dryrun.json)）
  - 主网 canary：`mainnet_canary_live`（[mainnet_canary_live.json](file:///e:/quant-sosofl/configs/profiles/mainnet_canary_live.json)）

### 止血与恢复

- 止血：`python -m tools.ops_pause on`
- 恢复：`python -m tools.ops_pause off`
- 证据：`ops_state.json` 与 `risk_events.jsonl`（见 [ops_pause.py](file:///e:/quant-sosofl/tools/ops_pause.py)、[run_executor.py](file:///e:/quant-sosofl/run_executor.py#L817-L851)）

## 角色：风控（Risk）

关注点：风险上限、风控原因可解释、放量护栏有效。

### 风控三条硬红线（任何一条触发都 NO-GO）

- `pause_entries=true`（health/ops 任一）
- `risk_mode!=NORMAL`
- 对账出现 ERROR 且策略要求 HALT/ONLY_REDUCE

### 风险预算与档位

- 风险预算由 `RISK_POLICY_PATH` + `MAX_TOTAL_NOTIONAL` 双约束控制。
- 默认 canary 建议使用 `risk_policy_rollout_300`（见 [risk_policy_rollout_300.json](file:///e:/quant-sosofl/configs/risk_policies/risk_policy_rollout_300.json)）。
- 放量必须逐档升级，且在 `pause/only-reduce` 时禁止升档（护栏见 [phase_e_auto_upgrade.py](file:///e:/quant-sosofl/tools/phase_e_auto_upgrade.py#L672-L699)）。

## 角色：开发（Dev）

关注点：执行闭环证据、策略变更可回归、产物契约不破坏。

### Dev 的最小验证闭环（本地/测试网优先）

- 跑单测：`python -m unittest discover -s tests -p "test_*.py"`
- 跑 smoke：`python -m tools.production_gate --profile smoke`
- 跑真实成交闭环（测试网）：按 [phase_e_testnet_trade_acceptance_checklist.md](file:///e:/quant-sosofl/docs/phase_e_testnet_trade_acceptance_checklist.md) 的 T1 验收

### 任何改动必须保证的产物契约

- `healthcheck.json / oms_state.json / risk_events.jsonl / reconciliation_report.jsonl / executor_events.jsonl` 字段保持向后兼容（下游 gates 会读）

## 一键验收命令块（把结论写成证据）

### 生成单页快照

```bash
python -m tools.phase_e_status_snapshot --write-file --window-minutes 60
cat $OUTPUT_DIR/status_snapshot.json
```

### 运行生产门禁

```bash
python -m tools.production_gate --profile rollout_300
```

### 无人值守链路检查（门禁中的 M19）

```bash
python -m tools.m19_unattended_ops_check --output-dir $OUTPUT_DIR --max-age-sec 1800
```

