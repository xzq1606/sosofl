---
name: "quant-handoff-capsule"
description: "生成可复制的交接胶囊并落盘到 docs/handover/recent_changes。用户说“继续/接手/交接/留痕/审计”或一次任务结束时调用。"
---

# Quant Handoff Capsule（交接胶囊）

目标：把“对话里做过什么、为什么这么做、证据在哪里、下一步是什么”固化成可复制文本，并同步写入文档系统，确保任何人/任何新会话都能无缝接手。

## 何时调用

- 用户说“接手/交接/留痕/审计/以后都这么做”
- 一次线上排障/止血/恢复/放量判断完成后
- 产线做了任何会影响状态的动作（例如 `ops_pause on/off`、apply/upgrade）

## 你需要提供

- 本次目标与范围（只读/实现/线上）
- OUTPUT_DIR（如果涉及证据链）
- 你希望落盘到哪一天的 recent_changes（默认当天）

## 输出要求（必须）

交接胶囊必须包含以下字段（缺失则视为不合格交付）：

- 本次目标：
- 现状诊断（确认了哪些事实）：
- 我做了什么（关键文件/入口）：
- 我没做什么（刻意不碰的范围）：
- 验证（跑了什么/看了哪些产物路径）：
- 结论（READY/HOLD/GO/NO-GO 等）：
- 证据三元组（路径 + ts_ms + gate report）：
- 风险与回滚（撤销步骤与影响范围）：
- 下一步（按优先级 1-3 条）：

## 输出格式

- 交接胶囊：按字段逐条输出（可复制到新会话）
- 如涉及可审计结论：必须包含“证据三元组（路径 + ts_ms + gate report）”

## 文档落盘规则（强制）

- 如果发生了代码/配置/流程变更：必须追加到当天 `docs/handover/14_recent_changes_YYYY-MM-DD.md`
- 如果新增了入口/工具：必须同时更新对应 runbook 并加入 `mkdocs.yml` 导航
- 如果不需要文档更新：必须在胶囊里写明原因

## 推荐结合 oneclick（更快产证据）

- 先拿一行事实：`quantctl oneclick status --output-dir $OUTPUT_DIR`
- 再拿一行结论：`quantctl oneclick conclude --output-dir $OUTPUT_DIR`
- 再拿恢复判定：`quantctl oneclick resume --output-dir $OUTPUT_DIR`
