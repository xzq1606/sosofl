---
name: "quant-duty-judge"
description: "基于 OUTPUT_DIR 产物与门禁报告给出值守结论（三元组证据链）。用户要“只看结论/是否开仓/only-reduce/止血恢复”时调用。"
---

# Quant Duty Judge（值守判官：只看结论）

## 何时调用

- 用户要“只给结论”“是否可以开仓/恢复开仓”“是否需要 only-reduce/ops_pause”
- 用户要基于实盘产物快速下结论、并要求可复现证据链
- 发生告警/对账异常/门禁失败，需要 5 分钟内给出止血动作

## 证据范围（只允许用这些）

仅允许使用 OUTPUT_DIR 下的产物与门禁报告（只读）：

- healthcheck.json
- executor_events.jsonl
- risk_events.jsonl
- reconciliation_report.jsonl
- daily_status.json（如存在）
- acceptance_runs/*（如存在）
- ops_state.json（如存在）

不得引用“猜测性的市场观点”；不得输出任何 secrets；不得整段回传原始日志。

## MCP 优先取证

当可访问远程服务器时，优先使用 MCP 读取上述产物，并只提取：

- 最新时间戳、关键字段、事件类型分布、失败项摘要
- 结论需要的最小证据，不回传全文

若 MCP 不可用，必须给出本地复现路径：需要用户提供 OUTPUT_DIR 路径或打包快照产物（例如 ops_snapshot/ops_audit_pack 的输出）。

## 输出格式（强制）

必须用“证据三元组”表达，且每条都可复现：

- 结论：GO/NO-GO + 动作（允许开仓/only-reduce/ops_pause/恢复条件）
- 证据：产物名 + 字段/事件类型 + 时间范围（或最近 N 条）
- 风险与回滚：误判代价 + 止血动作 + 触发条件

输出顺序：先 1 条总结论 → 再 3-7 条证据三元组 → 最后给 30 分钟内的 Next Actions（<=5 条）。

## 决策规则（默认）

除非证据明确支持 GO，否则默认 NO-GO：

- 若存在对账差异扩大、订单状态异常、门禁失败、或 healthcheck 显示 degraded/failed，则 NO-GO 或 only-reduce
- 若证据不足，输出【证据不足】并列出最需要的 3 个字段/产物

## 示例触发语

- “调用 quant-duty-judge：基于 /opt/quant-sosofl/reports_mainnet 的产物，给我是否允许开仓的结论与证据链。”
