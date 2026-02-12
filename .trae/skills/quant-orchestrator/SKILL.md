---
name: "quant-orchestrator"
description: "将专属方案、门禁验收、可观测性与 MCP 远程取证编排为一键输出。用户要“巨人肩上+量身定制+证据链”时调用。"
---

# Quant Orchestrator（总控编排：专属方案 + 证据链）

## 何时调用

- 用户要“巨人肩上集百家所长 + 深度思考 + 量身定制”且要求可落地、可验收、可回滚
- 用户希望把输出固化为统一产物：结论 + 证据链 + 门禁清单 + 放量路径
- 用户提到要结合 MCP（远程服务器/产物目录/日志快照）做事实取证

## 默认组合清单（隐式叠加的技能约束）

当本技能被触发时，默认叠加以下“工作契约”，避免输出发散：

- quant-custom-solution：方案必须贴合仓库契约并固化为提示词包
- quant-gates：所有关键结论必须能映射到门禁/验收项与证据产物
- quant-phasee：涉及放量/升档/恢复开仓时，必须给 GO/NO-GO 与证据链
- quant-security：敏感信息不出输出；最小权限与审计留痕为前提
- quant-observability：必须给可观测性字段/事件/指标的落地点与告警触发条件
- quant-oneclick：输出“证据三元组”（结论/证据/风险与回滚）优先

## 推荐编排流水线（固定顺序）

为了让“其他智能体/技能”在合适时机调用本技能，并把输出稳定收敛到可验收结论，推荐按以下顺序编排：

1) 取证（MCP 优先）：先拿到 OUTPUT_DIR 的最小证据集合（health/events/recon/gate）
2) 判官结论（quant-duty-judge）：对“是否开仓/only-reduce/止血/恢复/升档”给证据三元组
3) 契约验收（quant-contract-sheriff）：把“拟采取动作/拟上线改动/拟升档”映射为 GO/NO-GO 清单
4) 专属方案（quant-custom-solution）：在上述结论与验收边界内输出三阶段实施与回滚
5) 门禁落地（quant-gates/quant-phasee）：把方案进一步固化到门禁项、阈值来源与证据链

触发建议：

- 发生告警/异常：直接走 1→2→（必要时 3）
- 要上线/升档：走 1→3→2→4→5（先验收边界，再给可执行方案）

## 目标

把一次请求拆成“事实基线→诊断→方案→门禁→证据链→回滚”的编排流程，保证：

- 以仓库契约为准（入口、配置、OUTPUT_DIR 产物、门禁脚本）
- 外部搜索只做参考（不可臆造；必须标注不确定并给验证路径）
- 结论可复现（给到可核验产物与脚本路径）

## 编排策略（必须按顺序执行）

### 1) 事实基线（Repo Truth）

从仓库识别并引用（必须给路径）：

- Pipeline：run_daily_pipeline.py、run_universe_rank.py、run_execution_plan.py
- Executor：run_executor_loop.py、run_executor.py、tools/execute_plan.py
- Gates：tools/fast_gate.py、tools/production_gate.py、tools/preflight_gate.py
- Ops：tools/quantctl.py、tools/supervisor.py、tools/ops_snapshot.py、tools/ops_audit_pack.py
- 契约与文档：tools/runtime_env.py、docs/operational_contracts.md、docs/onboarding/path_b_executor_events.md、docs/ops_runbook.md、docs/quantctl.md

补充列出关键配置面：

- configs/daily_pipeline_*.json、configs/profiles/*.json、configs/risk_policy*.json、configs/risk_policies/*、configs/m*_acceptance*.json

### 2) 最少问题（Minimal Questions）

最多列 8 个关键问题，按 P0 优先；但不得停在提问上，必须给默认假设继续输出完整方案。

### 3) 外部参考（Giants + Search）

仅在需要补齐“通用理论/交易所规则/工程最佳实践”时做外部检索；要求：

- 标注来源类型（论文/官方文档/业界实践），不可伪造结论
- 外部结论必须落回到仓库契约：对应到哪个产物/门禁/指标能验证
- 若无法验证，必须降级为“候选假设”，并给最小验证实验

### 4) 诊断→方案（Diagnosis → Prescription）

诊断必须用链路表达：

- 症状 → 可能原因 → 需要的证据（产物/日志/门禁报告字段）→ 置信度

方案必须分层输出，并包含取舍：

- 策略研究层：口径一致性、过拟合防线、回测与实盘差异最小化
- 风控层：仓位、止损、only-reduce 流转、对账异常止血、恢复条件
- 执行层：限频、时间戳漂移、幂等与重试、订单状态机、撤单与 STOP 策略
- 工程与运维：配置契约、单实例锁、发布回滚、审计留痕、无人值守
- 可观测性：事件 schema、health、告警阈值、证据三元组

每条建议必须包含四件事：

- 为什么适合我们（结合“事实基线”）
- 代价与风险
- 如何验证（绑定产物或门禁）
- 失败如何回滚（触发条件 + 止血动作）

### 5) 门禁与证据链（GO/NO-GO）

输出 GO/NO-GO 清单（>=10项），每项绑定：

- 证据产物路径（OUTPUT_DIR 下的具体文件）
- 对应脚本路径（例如 tools/production_gate.py / tools/daily_status.py）
- 通过阈值（来自 configs/m*_acceptance*.json 或 profiles overlay）

### 6) MCP 远程取证（可选但优先）

当用户明确“以实盘产物为准”或要快速下结论时，优先用 MCP 从服务器读取：

- OUTPUT_DIR 下核心产物：healthcheck.json、executor_events.jsonl、risk_events.jsonl、reconciliation_report.jsonl、daily_status.json、acceptance_runs/*
- 仅做读取与摘要，不泄露 secrets，不回传大段敏感原文

若 MCP 不可用，必须给“本地复现取证路径”（用哪些脚本生成同等证据）。

#### MCP 取证模板（直接复用）

按“先结论所需证据→再补充证据”的顺序取数，避免把原始日志整段搬出：

- 目录索引：列出 OUTPUT_DIR 下 `healthcheck.json`、`daily_status.json`、`acceptance_runs/*` 是否存在与最新时间
- 事件抽样：对 `executor_events.jsonl` / `risk_events.jsonl` 只抽取最近 N 条的事件类型分布与关键字段（不回传全文）
- 对账摘要：对 `reconciliation_report.jsonl` 提取最近一次对账结论与差异摘要
- 门禁结论：读取最近一次 `acceptance_runs/<run_id>/` 的 GO/NO-GO 与失败项

## 输出格式（必须遵守）

1) 执行摘要（<=6条，按 ROI 排序）
2) 事实基线（路径 + 一句话职责）
3) 关键问题（最多 8 条）+ 默认假设
4) 诊断（症状→原因→证据→置信度）
5) 专属方案（分层 + 关键取舍）
6) 门禁与验收（GO/NO-GO >=10 项，证据绑定）
7) 实施路径（三阶段：最小可用→强化→放量，含回滚）
8) 风险登记册（Top10：触发信号/检测/止血/恢复）
9) 提示词包（完整版/值守版）

## 证据三元组（强制输出样式）

涉及“是否开仓/是否 only-reduce/是否止血/是否升档”等决策时，必须用三元组表达：

- 结论：GO/NO-GO + 动作（允许开仓/only-reduce/ops_pause/恢复条件）
- 证据：产物名 + 字段/事件类型 + 时间范围（可被复现）
- 风险与回滚：误判代价 + 止血动作 + 触发条件

## 示例触发语

- “调用 quant-orchestrator：结合仓库契约+外部权威参考+MCP 取证，给我一份最适合本项目的专属方案（含门禁与回滚）。”
