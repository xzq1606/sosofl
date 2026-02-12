---
name: "quant-observability"
description: "改进可观测性（events/health/alerts/schema）。当用户要新增事件字段、排查产物缺失或强化告警时调用。"
---

# Quant Observability（可观测性与证据链）

## 何时调用

- 新增/调整 JSONL 事件（executor_events/risk_events/alerts）字段或 schema
- 排查“为什么没有产物/事件断档/healthcheck 不更新”
- 强化告警：从产物提取更可操作的摘要，推送到通知通道

## 你需要提供

- 关注的产物文件名与时间窗口
- 现有事件样例（脱敏）与期望新增字段/规则
- 告警接收端：Telegram/Webhook/Server酱 等（仅渠道类型与配置文件路径）

## 助手应做

- 对齐事件 schema：字段、严重度、时间戳、run_id/trace_id（以仓库文档为准）
- 明确“写入者/消费者”：哪个模块写哪个产物，哪个工具读取并汇总
- 为缺失场景设计兜底：至少保证 healthcheck 与关键告警可达

## 输出格式

- schema 变更点（字段级）
- 回放验证：用历史 jsonl 证明新规则不误报/不漏报
- 运维可用性说明：告警在什么条件下触发、应采取什么动作

