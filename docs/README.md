# 文档目录说明（docs/）

本仓库的文档**同时面向**：

- LLM（Trae 内的 GPT 系列）：用于快速定位入口、产物真相层、禁止事项与可执行命令
- 交接与运维：用于接手、值班、发布、复盘与审计留痕

最后更新：2026-02-04  

## 文档系统与“同步”口径

- 文档站点：MkDocs（源：`docs/`；nav：`mkdocs.yml`；构建产物：`.site/`）
- 项目最终目标：全自动 Binance 智能做空盈利性量化系统（以质量门禁与证据链为前置）
- 运行进度/证据链：不进入 MkDocs 站点，而是写入服务器 `OUTPUT_DIR`（例如 `acceptance_runs/`、`daily_reports/`、`decision_bundle.json`）
- 同步原则：
  - “当日运行进度”以 `OUTPUT_DIR` 产物为准（可直接发群/留痕）
  - “可复用的 SOP/处置表/口径解释”沉淀到 `docs/`（Runbook / Handover / ADR）
  - 代码/配置/运维流程一旦改动，默认需要同步更新 `docs/`（如果确实不需要，必须在交接胶囊里写明原因）

本仓库对文档的最低门禁：

```bash
python -m tools.docs_nav_audit
python -m tools.docs_qa_check
```

## 如何让助手主动推进（建议复制粘贴）

- 你只要给“目标 + 约束 + 验收口径”，其余默认由助手自行查代码/查文档/改动并验证
- 如果你不说“只读”，默认允许：读全仓、改代码、加最小必要测试、跑自检并给出可回滚的变更
- 你不需要写很长；一句话也可以，但要把“什么算完成”说清楚（例如：产物文件、报表字段、门禁结果）

可复制模板：

```
请你作为 owner agent 主动推进：<目标/问题>。
约束：<不能动哪些模块/不能上线/只能改文档/必须兼容哪些环境>。
验收：<你要交付的文件/产物/截图/日志关键词/通过哪些 gate>。
输出：先给结论，再给改动清单与验证结果；如果有风险，给回滚方案与下一步。
```

## 顶级模板（更能“释放性能”，建议用于复杂需求）

使用方式：把你关心的字段填上，空着也行；我会按“先查清楚→给结论→落地改动→验证→交付”的顺序自己推进。

```
角色：你是 owner agent（默认自主推进，不等我逐条催促）。

1) 背景（可选）
- 现状：<现在是什么样/遇到什么问题/有什么数据或现象>
- 影响：<影响哪些用户/资金/稳定性/效率>
- 优先级：<必须今天/本周/可慢慢来>

2) 目标（必填）
- 我想要的最终结果：<一句话描述“完成后长什么样”>
- 非目标（可选）：<明确哪些不做，避免跑偏>

3) 约束与权限（尽量明确）
- 允许改动：<只改文档/可改代码/可改脚本/可改配置>
- 禁止事项：<不能上服务器/不能动交易接口/不能改策略逻辑/不能改产物口径等>
- 兼容要求：<Windows/Server/Linux/特定 Python 版本/不能引入新依赖等>
- 风险偏好：<保守优先/收益优先/可接受小范围试错>

4) 验收口径（必填，越具体越省心）
- 必须交付：<哪些文件/哪些产物/哪些截图/哪些日志关键词>
- 必须通过：<哪些 gate/自检/回测/运行时健康检查>
- 对比基线：<和现在相比提升什么：正确性/速度/稳定性/可观测性/收益>

5) 输入材料（可选）
- 相关路径/文件：<你知道的入口就写>
- 复现步骤：<能稳定复现就写>
- 参考资料：<你认可的权威来源/内部口径/论文/链接>

6) 我应该如何输出（可选，不写也会按默认）
- 输出顺序：先结论 → 改动清单 → 验证结果 → 风险与回滚 → 下一步
- 展示形式：<简短版/详细版/面向非技术/面向交接与审计>
- 记录要求：<需要留证据链：产物路径/时间戳/配置快照/关键日志>

7) 默认执行约定（你不写也会这样做）
- 先做“侦察”：定位入口、关键约束、现有产物契约与门禁
- 再做“最小改动”：能用小改动解决就不做大重构
- 必做“验证”：跑最小自检/生成可对照证据；如果无法验证，会明确说明缺口与替代方案
- 必给“回滚”：改动可撤销、风险点透明
```

常用快捷模式（只写一行也能触发）：

```
模式：只读（只允许查仓库与文档，不改任何文件）
模式：文档（只改 docs/，产出交接可读的说明）
模式：实现（允许改代码 + 最小测试/自检 + 验证产物）
模式：线上（允许给出上服务器的 SOP，但默认不直接执行线上动作）
```

## quant-sosofl 项目专属填法（让下一个模型也能直接接手）

- 本项目两条硬约束：唯一真相目录 `OUTPUT_DIR`；唯一裁判口径 `decision_bundle.json`（结论必须能由 `refs` 打开证据）
- 你不确定怎么填时，只要写这三项就够：模式 + 目标 + 验收；我会自动补齐“入口、产物契约、门禁、验证”
- 更完整的 LLM 快速上手： [llm/quickstart.md](file:///e:/quant-sosofl/docs/llm/quickstart.md)（含排障顺序与最低验收门槛）
- 完整可复制模板（更适合长期复用/交接给下一个模型）：[llm/owner_agent_template_quant_sosofl.md](file:///e:/quant-sosofl/docs/llm/owner_agent_template_quant_sosofl.md)

建议你在“目标”里优先写清楚你关心的阶段（选一个或多个）：

- Pipeline（生成计划）：入口通常是 `run_daily_pipeline.py`，产物以 `execution_plan_YYYYMMDD.csv`/`runs/<run_id>/manifest.json` 为主
- Executor（执行计划）：入口 `run_executor_loop.py`/`run_executor.py`，关键产物包含 `healthcheck.json`、`executor_events.jsonl`
- Gates / Phase E（裁判与放量）：关键实现 `tools/fast_gate.py`、`tools/production_gate.py`，证据链以 `decision_bundle.json`、`acceptance_runs/<run_id>/*` 为主

验收口径常用写法（直接复制改几个词）：

```
验收：
- 证据链：decision_bundle.json 的 decision/action/reasons/refs 自洽，refs 可打开到对应报告
- 产物：OUTPUT_DIR 下的 healthcheck.json / execute_plan_result.json / daily_reports/* / acceptance_runs/*（按本次目标取其一）
- 门禁：fast_gate/production_gate（按需）结论为 GO 或达到我指定的阈值
- 留痕：如触发 NO-GO/异常，需要追加 alerts.jsonl 并解释原因与处置建议
```

交接给下一个模型时，默认要求我在输出末尾附带“交接胶囊”（可直接复制到新会话）：

```
交接胶囊：
- 本次目标：
- 我做了什么（含关键文件路径）：
- 我没做什么（刻意不碰的范围）：
- 如何验证（我实际跑了哪些检查/看了哪些产物路径）：
- 当前结论（GO/NO-GO/READY/HOLD 等）与证据（refs 指向）：
- 风险与回滚（如果要撤销，改哪些文件/恢复哪些配置）：
- 下一步建议（按优先级 1-3 条）：
```

## 推荐阅读顺序

0) 一页总览（先把全局图装进脑子）：[at_a_glance.md](file:///e:/quant-sosofl/docs/at_a_glance.md)  
0.5) 系统图谱（模块/入口/产物/排障顺序）：[system_map.md](file:///e:/quant-sosofl/docs/system_map.md)
1) 交接索引（新接手必读）：[handover/README.md](file:///e:/quant-sosofl/docs/handover/README.md)  
2) 运维手册（线上排障/止血/发布）：[ops_runbook.md](file:///e:/quant-sosofl/docs/ops_runbook.md)  
3) 架构概览： [architecture.md](file:///e:/quant-sosofl/docs/architecture.md)  
4) 事件与产物 schema： [event_schema.md](file:///e:/quant-sosofl/docs/event_schema.md)  
5) 里程碑定义与清单： [milestone_definitions.md](file:///e:/quant-sosofl/docs/milestone_definitions.md)、[milestone_checklist.md](file:///e:/quant-sosofl/docs/milestone_checklist.md)
6) 文档写作规范（面向模型与交接）：[doc_conventions.md](file:///e:/quant-sosofl/docs/doc_conventions.md)
7) 服务器落地验收协议（服务器优先）：[server_acceptance_protocol.md](file:///e:/quant-sosofl/docs/server_acceptance_protocol.md)

## 交接文档套件（docs/handover/）

- [handover/01_project_overview.md](file:///e:/quant-sosofl/docs/handover/01_project_overview.md)
- [handover/02_dev_environment.md](file:///e:/quant-sosofl/docs/handover/02_dev_environment.md)
- [handover/03_code_structure.md](file:///e:/quant-sosofl/docs/handover/03_code_structure.md)
- [handover/04_deployment_ops.md](file:///e:/quant-sosofl/docs/handover/04_deployment_ops.md)
- [handover/05_testing.md](file:///e:/quant-sosofl/docs/handover/05_testing.md)
- [handover/06_handover_items.md](file:///e:/quant-sosofl/docs/handover/06_handover_items.md)
- [handover/local_vs_server_diff.md](file:///e:/quant-sosofl/docs/handover/local_vs_server_diff.md)
- Phase E 一页全景（唯一裁判口径）：[phase_e_handover_one_pager.md](file:///e:/quant-sosofl/docs/phase_e_handover_one_pager.md)
- Phase E 交接执行手册（SOP + 决策树 + 证据链）：[phase_e_handover_execution_playbook.md](file:///e:/quant-sosofl/docs/phase_e_handover_execution_playbook.md)
- Phase E M14 阈值定标指南：[handover/14_phase_e_m14_calibration_guide.md](file:///e:/quant-sosofl/docs/handover/14_phase_e_m14_calibration_guide.md)
- Phase E 交接演练模板：[handover/15_phase_e_handover_drill_template.md](file:///e:/quant-sosofl/docs/handover/15_phase_e_handover_drill_template.md)

## 其他文档

- ADR：`docs/adr/`
- 盈利优先运行模型（Production-First）： [profit_first_operating_model.md](file:///e:/quant-sosofl/docs/profit_first_operating_model.md)
- 统一入口（命令聚合）： [quantctl.md](file:///e:/quant-sosofl/docs/quantctl.md)
- LLM Context Pack（给 Trae/GPT 用）： [llm/context_pack.md](file:///e:/quant-sosofl/docs/llm/context_pack.md)
- 投产链路： [production_chain_sop.md](file:///e:/quant-sosofl/docs/production_chain_sop.md)
- Phase E 服务器部署： [server_phase_e_deploy.md](file:///e:/quant-sosofl/docs/server_phase_e_deploy.md)
- Phase E 放量 Runbook： [phase_e_rollout_runbook.md](file:///e:/quant-sosofl/docs/phase_e_rollout_runbook.md)
- Phase E 自动升档（半自动默认）： [phase_e_auto_upgrade.md](file:///e:/quant-sosofl/docs/phase_e_auto_upgrade.md)
- Phase E 控制面互斥（全局锁覆盖清单与执行规则）： [phase_e_control_plane_mutex.md](file:///e:/quant-sosofl/docs/phase_e_control_plane_mutex.md)
- Phase E 产物契约与定时器映射（证据链地图）： [phase_e_artifacts_matrix.md](file:///e:/quant-sosofl/docs/phase_e_artifacts_matrix.md)
- 盈利迭代： [profit_playbook.md](file:///e:/quant-sosofl/docs/profit_playbook.md)、[prod_profit_rollout.md](file:///e:/quant-sosofl/docs/prod_profit_rollout.md)
- 策略语义（对冲 vs 趋势）： [strategy_semantics.md](file:///e:/quant-sosofl/docs/strategy_semantics.md)
- 多策略组合（最小实现）： [strategy_allocation.md](file:///e:/quant-sosofl/docs/strategy_allocation.md)
- 策略模块模板（研究→产线）： [strategy_module_template.md](file:///e:/quant-sosofl/docs/strategy_module_template.md)
- 候选策略思路清单（供讨论）： [strategy_candidate_ideas.md](file:///e:/quant-sosofl/docs/strategy_candidate_ideas.md)
- 策略打磨卡片（把思路变成可测策略）： [strategy_polishing_cards.md](file:///e:/quant-sosofl/docs/strategy_polishing_cards.md)
- 策略净收益对比（可复现）： [strategy_profitability_compare.md](file:///e:/quant-sosofl/docs/strategy_profitability_compare.md)
- 交易所变更监控： [binance_change_watch.md](file:///e:/quant-sosofl/docs/binance_change_watch.md)

## Trae 聊天历史（导入版）

> 用于“新账号/新同事”快速理解历史决策与改动脉络；配套 JSON 索引用于结构化检索与统计。

- 通用入口： [trae_history_ingested.md](file:///e:/quant-sosofl/docs/trae_history_ingested.md)（索引： [trae_history_ingested.index.json](file:///e:/quant-sosofl/docs/trae_history_ingested.index.json)）
- user226118751109： [trae_history_user226118751109_ingested.md](file:///e:/quant-sosofl/docs/trae_history_user226118751109_ingested.md)（索引： [trae_history_user226118751109_ingested.index.json](file:///e:/quant-sosofl/docs/trae_history_user226118751109_ingested.index.json)）

## RepoWiki（更细粒度设计与 API 文档）

仓库内置的更详细文档位于：`.qoder/repowiki/zh/content/`（包含架构设计、核心模块与 API 参考）。
