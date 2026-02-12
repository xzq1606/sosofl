---
title: 最近改动（2026-02-05）
---

# 最近改动（2026-02-05）

## 一键运维（Oneclick）扩展与统一入口

- 新增 `oneclick_bundle`：一次输出 status + conclude + resume_check，并提供 A：极简+建议的稳定格式（text/json）
- `oneclick_bundle` 纳入 `decision_bundle.json`：若存在则输出 decision/action，并在 JSON 中返回 decision_bundle
- `oneclick_bundle` 纳入对账快照：若存在则输出 recon_ok，并在 JSON 中返回 reconciliation_last
- `oneclick_resume` 支持 `--policy`：恢复开仓判定阈值从 `configs/oneclick_resume_policy.json` 读取，命令行可覆盖
- `quantctl oneclick` 增加 `bundle` 子命令：统一入口更短、更不易写错
- 对账门禁口径硬化：`reconciliation_report.jsonl` 增加 ok/severity/counts/diffs；Phase E pipeline hard gate 支持按 ok 或 severity 判定，并把 reconciliation_report 写入 decision_bundle.refs
- decision_bundle 增加 signals.reconciliation：把对账判定快照（ok/severity/counts/diffs/ts）直接写进裁判文件，便于模型只读裁决
- 对账失败建议动作固化：pipeline 会在 suggested_actions 中追加 FIX_RECONCILIATION（带 blockers 与 recon_report ref）
- decision_bundle 增加 signals.health 与 signals.only_reduce：把健康新鲜度/暂停状态与 ONLY_REDUCE 触发窗口结构化写入裁判文件，并追加 ENFORCE_ONLY_REDUCE/RESTART_EXECUTOR_LOOP 等建议动作
- 新增 decision_bundle 合同校验：`tools/decision_bundle_contract_check.py`（可在任意 OUTPUT_DIR 上只读验证裁判文件结构与 refs）
- decision_bundle 增加 signals.execute_plan：把 execute_plan_result.json 的 dry_run/新鲜度结构化写入裁判文件，并追加 CONFIRM_EXECUTION_PLAN/FIX_EXECUTION_PLAN_PIPELINE 建议动作
- decision_bundle 版本化与注册表：新增 schema_version/signals_version/actions_version；suggested_actions 统一模板与稳定合并；提供 `docs/evidence/decision_bundle_schema_v2.json` 与 `tools/decision_bundle_registry.py`
- decision_bundle 增加 signals.exec_quality / signals.cost_deviation / signals.error_budget：把执行质量红线、成本偏离红线、错误预算冻结做成结构化信号，便于 LLM 只读裁决
- 证据打包增强：`tools/pack_phasee_evidence.py` 改为优先读取 `decision_bundle.refs` 自动收集证据（并去重 tar 内重复条目）
- signals 口径补强：新增 signals 注册表与默认 cap_age_sec，并让 exec_quality/cost_deviation/error_budget 输出 age_sec/cap_age_sec；合同校验同步要求 freshness_required signals 必须包含新鲜度字段
- 误报治理闭环：pipeline 追加 decision_bundle_events.jsonl（裁判快照事件流），并新增 `tools/phase_e_signal_governance_report.py` 输出 signal_governance_report.json

## MCP（Trae）只读能力增强

- MCP server 新增只读工具：`oneclick_status`、`oneclick_conclude`、`oneclick_resume_check`、`oneclick_bundle`
- 目标：减少沙盒/引号/重定向导致的失败，直接返回结构化 JSON（不含任何密钥）

## Skills（更贴合项目工作流）

- 新增/固化：
  - `quant-oneclick`：一键运维入口与证据三元组口径
  - `quant-docs-sync`：变更必须归档到 docs + A 输出格式固化
  - `quant-handoff-capsule`：交接胶囊字段与落盘规则固化

## 文档同步

- 新增运维一键工具说明：`docs/ops_oneclick_tools.md`
- MCP 接入文档补充一键入口与内置工具说明：`docs/mcp_setup.md`
- 文档规范补充“变更归档必须”与 A 输出口径建议：`docs/doc_conventions.md`
- LLM 文档补充 Trae GPT-5.2 Max 专属作业手册与入口引用：`docs/llm/trae_gpt52_max_playbook.md`
