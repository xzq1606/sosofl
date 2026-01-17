## 目标
- 在 Binance Futures Testnet 上一次性跑通“按 execution_plan 执行”的最小交易闭环：调仓→止损保护→计划外仓位处理→证据落盘→gate 验收保持 GO。

## 运行形态与安全阀
- 仅允许 testnet 下单（检测非 testnet 立即硬停）。
- 发单前必须显式确认：`EXECUTOR_MODE=live` 且 `CONFIRM_EXECUTE_PLAN=1`（或 `CONFIRM_LIVE=1`）。
- API 密钥只读环境变量，不写仓库/不落盘。

## 执行闭环实现
- 计划内调仓：按 `execution_plan_*.csv` 计算目标 notional 与差额，market 调整到位；clientOrderId 由 `plan_hash+symbol+动作` 派生，保证幂等。
- 止损保护：检查计划内持仓 STOP；缺失时按 policy：`HALT` 或补挂 reduce-only STOP（覆盖目标仓位规模）。
- 计划外仓位：检测不在 plan 的持仓/挂单，按 policy：`HALT` 或 reduce-only 清理，并落盘证据。

## 证据与验收
- 事件流：`executor_events.jsonl` 记录 PLAN_EXECUTOR_START/END、STOP_SENT、ORDER_ERROR 等。
- 运行状态：`oms_state.json` 记录最近一次 `execution_plan_apply` 摘要（plan_hash、动作数、结果 top）。
- 验收：
  - 开发：`preflight_gate` 必须 GO（dev_quick）。
  - 稳定：`production_gate --m6-cfg smoke` 在覆盖足够快照后 GO。

## 一键入口（不再需要逐步指令）
- dry-run 一键：pipeline → soak_start → executor_loop（自动 apply plan dry-run）→ preflight/production_gate。
- testnet live 一键：同上，但要求 CONFIRM 与 testnet 环境（你已提供密钥即可）。

## 硬停条件（触发即自动停并汇报）
- 非 testnet 下单迹象、未 CONFIRM 的 live 意图、policy 指定 HALT、gate NO-GO（除非你明确允许忽略）。

## 你的一次性确认
- 选择运行形态：
  - A：全程 dry-run（零风险）
  - B：允许 testnet 真下单（满足确认与密钥前提）
- 你回复选择后，我立即按本方案执行到完成，无需再逐步“继续”。