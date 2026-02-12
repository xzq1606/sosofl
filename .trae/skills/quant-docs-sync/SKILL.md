---
name: "quant-docs-sync"
description: "把代码/流程变更归档到 docs（runbook+recent_changes），并固化 A 极简输出格式。用户要求“以后都这么做”、或要补交接/审计材料时调用。"
---

# Quant Docs Sync（文档归档与输出口径）

目标：让“对话里的结论/改动”不会丢失，确保每次改动都能被交接、审计与复盘。

## 何时调用

- 用户问“这次改动有没有写进文档系统/交接材料”
- 增加/修改了运维入口、门禁、放量/止血策略、证据链口径
- 用户要求固定输出格式（例如 A：极简 + 建议），希望以后默认遵循

## 你需要提供

- 本次变更涉及的文件路径（代码/配置/文档）
- 影响的 runbook（例如 Phase E / ops / release / onboarding）
- 验收口径（若无则默认：qa_check + 证据三元组）

## 必须遵守的归档规则

- 有代码/配置/流程改动：至少更新 1 个相关 runbook，并在 `docs/handover/14_recent_changes_YYYY-MM-DD.md` 追加摘要
- 新增入口/工具：必须写一页专用说明，并加入 `mkdocs.yml` 导航；同时在 ops_runbook 给出入口链接
- 如果“无需更新文档”：必须在交接胶囊或最近改动里写明原因

## 输出格式

- A 模式（极简 + 建议）：结论 + 证据三元组 + 深度建议
- 归档清单：runbook 更新点 + recent_changes 追加点（文件路径级别）

## A 模式（极简 + 建议）固定输出

输出应严格分为两段：

1) 极简结论（机器可审计）
- 结论：一句话
- 证据三元组：`结论文件路径 / ts_ms / gate report 路径`

2) 深度建议（人可决策）
- 关键判断：1-3 条
- 风险与边界：1-2 条
- 下一步：1-3 条（每条可执行、可验收）

## 推荐归档位置（按类型）

- 运维入口与止血：`docs/ops_runbook.md` + `docs/ops_oneclick_tools.md`
- Phase E 放量/门禁：`docs/phase_e_*` 系列 + 最近改动
- LLM 行为契约/输出口径：`docs/llm/owner_agent_template_quant_sosofl.md` + `docs/doc_conventions.md`
