# 东京主网盈利化 Playbook

## 目标与原则

- 目标：在风险可控前提下，实现可持续、可复盘的主网盈利运行
- 原则：先可控（止血/证据链/门禁）→ 再闭环（计划→执行→对账）→ 再小额放量 → 最后规模化

## 系统分层（避免把“策略问题”和“系统问题”混在一起）

- 基础设施层：时钟、限频、网络、进程纳管、输出目录契约
- 执行层：execution_plan、下单/撤单、幂等、只减仓、对账一致性
- 策略层：信号质量、持有期、资金费率/费用/滑点、回撤与尾部风险
- 报表与门禁层：daily_status、attribution、cost_deviation、production_gate 的 GO/NO-GO

策略再强，如果基础设施层不稳或执行层不闭环，最终表现就是“跑起来但不赚钱/不下单/频繁止血”。

## 关键安全开关（必须掌握）

- `tools/ops_pause.py on|off`：暂停开仓/恢复开仓（最小动作止血）
- `APPLY_EXECUTION_PLAN`：是否执行计划（建议 1）
- `CONFIRM_EXECUTE_PLAN`：是否允许执行计划进入 live 意图（建议先 0，验证后再 1）
- `ALLOW_MAINNET_LIVE`：主网下单总开关（必须显式为 1 才允许主网下单）

推荐默认姿态（上线前/未充值前）：

- `EXECUTOR_MODE=live` 允许真实连通性与对账验证
- `APPLY_EXECUTION_PLAN=1` + `CONFIRM_EXECUTE_PLAN=0`（执行计划但仅 dry-run，不会触发真实下单）
- `pause_entries=true`（保持止血）
- `ALLOW_MAINNET_LIVE=0`

## 小额放量阶梯（rollout ladder）

### 档位 0：Dry-run 稳态

- 目标：产物不断档；对账持续 OK；time skew 告警可控；计划每日更新；执行计划 dry-run 成功
- 允许：`ALLOW_MAINNET_LIVE=0`，`CONFIRM_EXECUTE_PLAN=0`

### 档位 1：小额实盘（1–3 天）

- 前置：充值完成；档位 0 通过；无持仓/无挂单残留
- 动作：
  - 设置 `ALLOW_MAINNET_LIVE=1`
  - 设置 `CONFIRM_EXECUTE_PLAN=1`
  - 逐步把 `pause_entries` 从 true 切到 false（推荐在人工看护窗口进行）
- 风控建议：
  - 单标的、低 notional、低杠杆
  - 严格止损与最大持仓数（建议 max_positions=1）
- NO-GO：任何对账异常、频繁限频、time skew 告警风暴、重复下单/漏止损证据

### 档位 2：受控放量（3–7 天）

- 目标：净收益明显大于成本偏差；回撤在风险门槛内；执行质量稳定
- 动作：逐级提升 notional 与标的数量（每次只动一个维度）

### 档位 3：可规模化（持续）

- 目标：把“是否允许放量”固化为门禁条款（production_gate profile）
- 动作：把 PnL/回撤/成本偏差/归因覆盖率写入验收阈值，形成机器裁决

## 策略盈利验证方法（避免回测幻觉）

每个策略要同时给出三类证据：

- 信号证据：在哪些行情阶段有效/无效；胜率与盈亏比的分布；尾部损失
- 成本证据：手续费、滑点、资金费率对净收益的吞噬比例（越短周期越敏感）
- 执行证据：部分成交、撤单、限频退避、only-reduce 止血对策略的影响

建议在进入档位 1 前先完成：

- 本地回放（含成本模型）确认净收益为正
- 小额实盘验证 1–3 天，确认“净收益口径”与报表一致

## 运行与验收（每日例行）

- 计划链：确认 OUTPUT_DIR 根目录存在当天 `execution_plan_YYYYMMDD.csv`
- 执行链：确认 `execute_plan_result.json` 更新、对账持续 OK、风险事件无异常
- 门禁：跑 `tools.production_gate --profile smoke|prod` 并留存输出
- 报表：每日 `daily_status.json` 与 `daily_status_simple.md` 产出完整

## 回滚与止血（任何时刻可执行）

- 最小止血：`tools/ops_pause.py on`
- 回退主网下单：`ALLOW_MAINNET_LIVE=0` 或 `CONFIRM_EXECUTE_PLAN=0`
- 终止循环：停止对应 systemd service（例如 mainnet executor loop）
