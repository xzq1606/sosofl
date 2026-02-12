---
name: "quant-ops"
description: "systemd/任务计划/告警/止血工具的排障与演练。当用户提到线上异常、需要止血或看日志时调用。"
---

# Quant Ops（运维与止血）

## 何时调用

- 线上 executor/supervisor 重启频繁、卡死、锁冲突、产物不更新
- 告警爆发，需要快速判断影响面与执行止血（暂停/only-reduce/平仓等）
- 需要把一次排障沉淀为 runbook 与可自动化检查

## 你需要提供

- 运行平台：Linux systemd 或 Windows 任务计划
- OUTPUT_DIR 路径与最近一次异常时间窗口
- 可获得的日志：journalctl 或产物中的 events/alerts/risk_events

## 推荐排障顺序（助手应遵循）

1. 先看“是否还在产生产物”：healthcheck / events / alerts 的时间戳推进
2. 再看“门禁是否 NO-GO”：fast_gate / production_gate 输出与证据
3. 再看“执行是否被止血”：ONLY_REDUCE、ops_pause、flatten 工具是否触发
4. 最后看“系统层原因”：systemd 状态、重启原因、锁目录与磁盘空间

## 常用能力点

- systemd unit 与 timer（deploy/systemd）
- 止血与处置：`tools/ops_pause.py`、`tools/flatten_all_positions.py`、`tools/auto_remediate.py`
- 告警汇总与通知：`tools/alerts_summary.py`、`tools/telegram_notifier.py`

## 输出格式

- 影响评估（执行是否继续/是否有持仓风险）
- 止血建议（最小动作）
- 根因假设列表（按优先级）
- 长期修复建议（可落地的工程项）

