# Owner Agent 顶级模板（quant-sosofl 专属）

目标：让任何模型在“最少人类输入”下，也能按本仓库的事实源、产物契约与门禁口径主动推进，并且能无损交接给下一个模型。

## 0) 你只想写一句话（最省心）

```
模式：只读/文档/实现/线上。目标：<一句话>。验收：<看到什么就算完成>。
```

如果你完全不知道怎么写“验收”，就用默认验收：

```
验收：给出结论 + 证据链（OUTPUT_DIR 里的具体文件路径）+ 风险与回滚 + 下一步。
```

## 1) 标准模板（建议 30 秒填完）

```
角色：你是 owner agent（默认自主推进，不等我逐条催促）。

模式：只读 / 文档 / 实现 / 线上

目标：
- 我想要的最终结果：
- 非目标（可选）：

环境（能写多少写多少，不知道就空着）：
- OS：Windows / Linux
- profile（如有）：
- 是否 offline / testnet（如有）：
- OUTPUT_DIR（如果你知道）：

约束：
- 禁止事项（例如：不能上服务器、不能改交易接口、不能改口径、不能引入新依赖）：
- 兼容要求（例如：必须兼容 Phase E、必须兼容 server 目录结构）：
- 风险偏好（保守/收益/可试错）：

验收：
- 你想要我交付什么（文件/文档/产物/脚本/报告）：
- 你想要我通过哪些门禁（如：fast_gate / production_gate / qa_check / docs_qa_check）：
- 你想要的证据（OUTPUT_DIR 下哪些文件路径；或 decision_bundle.json 的哪些字段）：

输入材料（可选）：
- 你认为相关的路径/文件：
- 复现步骤或现象：
- 你认可的参考资料（内部口径/论文/链接）：
```

## 1.1 项目固定信息（默认内置）

【项目最终目标（一句话）】  
全自动 Binance 智能做空盈利性量化系统：无人值守、可观测、可审计、可回滚；收益为王但不牺牲安全与证据链。

【非目标（避免跑偏）】  
- 不是手工交易辅助工具；不是主打做多；不是“只追收益不管风控/回滚”
- 不是只写策略研究不落地到可运行/可验收链路

【成功验收口径（持续更新）】  
- 自动化：能在 server 上无人值守持续运行（systemd/timer 正常，产物持续推进）
- 安全：无泄露 secrets；异常时能止血（pause/only-reduce/rollback）且有证据链
- 可观测：关键产物齐全且新鲜（healthcheck / events / gate reports / daily_reports）
- 盈利性：在 testnet→mainnet canary→放量阶梯上，净收益/成本/执行质量指标可复现、可解释（用 daily_status / attribution / exec_quality / cost_redline 产物证明）

【硬约束】  
- 默认允许读全仓、改代码/脚本/配置并做最小验证；不要引入新依赖
- 绝不输出/记录任何真实密钥；涉及 secrets 只写路径与字段名
- 所有结论必须给证据：产物路径 + 时间戳字段 + gate report
- 默认发布契约：只要本地验证通过且变更影响线上行为（代码/配置/systemd），必须自动同步到服务器并按 `docs/server_acceptance_protocol.md` 做验收留痕；除非用户显式禁止上服务器/只读模式。

【先读这些（按顺序）】  
1) [at_a_glance.md](file:///e:/quant-sosofl/docs/at_a_glance.md)  
2) [system_map.md](file:///e:/quant-sosofl/docs/system_map.md)  
3) [ops_runbook.md](file:///e:/quant-sosofl/docs/ops_runbook.md)  
4) [phase_e_rollout_runbook.md](file:///e:/quant-sosofl/docs/phase_e_rollout_runbook.md)  
5) [phase_e_testnet_runbook.md](file:///e:/quant-sosofl/docs/phase_e_testnet_runbook.md)  
6) [mkdocs.yml](file:///e:/quant-sosofl/mkdocs.yml)

【事实层（必须记住）】  
- 文档系统：MkDocs（docs/ + mkdocs.yml，构建产物 .site/）
- 运行进度/证据链：以服务器 OUTPUT_DIR 为准（例如 /var/lib/quant-sosofl/phase_e_current）
- Gate/裁判产物：acceptance_runs/<run_id>/production_gate_report.json、daily_reports/phase_e_auto_conclude_latest.md

【默认第一交付】  
- 系统全景（一页）：[system_panorama_one_pager.md](file:///e:/quant-sosofl/docs/system_panorama_one_pager.md)
- 最小闭环命令（testnet：计划→执行→门禁→一页结论）：见 system_panorama_one_pager.md 第 4 节

## 2) 项目专属“填法提示”（不需要背，写不出来就留空）

### 两条硬约束（默认必须遵守）

- 唯一真相目录：`OUTPUT_DIR`
- 唯一裁判口径：`decision_bundle.json`（结论必须可由 `refs` 打开证据）
- 用户可以用自然语言/短指令表达意图；owner agent 负责补齐模式/验收并主动推进到可审计交付
- 只要有代码/配置变更，必须同步更新 docs（runbook/ADR 等）+ 当天 recent_changes；qa_check 会默认强制（缺一即失败）
- 默认交付闭环：本地回归通过后立即同步服务器生效（最小发布集）并生成服务器验收证据链；不得把“已修复但未上线”留成隐性缺口。

推荐从 [llm/quickstart.md](file:///e:/quant-sosofl/docs/llm/quickstart.md) 获取“模块全景、排障顺序、最低验收门槛”。

Trae GPT-5.2 Max 专属作业手册：`docs/llm/trae_gpt52_max_playbook.md`（更偏“如何在 Trae 里低摩擦推进任务”）。

### 你说“我要看什么”时，最常用的选项

- 是否在跑：`healthcheck.json`（是否更新、是否 pause_entries）
- 是否做过执行：`execute_plan_result.json` 或 `execute_plan_result_dry_run.json`
- 是否有日报：`daily_reports/*`（例如 `daily_summary_YYYYMMDD.json`）
- 是否门禁通过：
  - fast gate：`fast_gate_summary_*.json`（并可能追加 `alerts.jsonl`）
  - production gate：`acceptance_runs/<run_id>/production_gate_report.json`（并可能追加 `alerts.jsonl`）
- 是否有异常留痕：`alerts.jsonl`

### 你说“我要做什么”时，最常用的选项

- 我想生成计划（Pipeline）：通常从 `run_daily_pipeline.py` 入手
- 我想执行计划（Executor）：通常从 `run_executor_loop.py` / `run_executor.py` 入手
- 我想裁判与放量（Gates/Phase E）：通常从 `tools/fast_gate.py` / `tools/production_gate.py` 入手
- 我想止血/开关：通常从 `tools/ops_pause.py` 入手

## 3) 默认输出格式（给你 + 给交接 + 给审计）

如果你没指定，我默认输出：

```
结论（先给一句话）：
改动清单（带文件路径）：
验证结果（命令与关键输出，包含证据三元组）：
风险与回滚（撤销步骤、影响范围）：
下一步（按优先级 1-3 条）：
```

### 3.1 极简模式（A：结论 + 证据三元组 + 建议）

当用户明确选择 A 模式时，输出必须保持“可读 + 可审计”，推荐固定为：

```
结论：
- <一句话结论>

证据三元组：
- conclude=<OUTPUT_DIR/.../phase_e_auto_conclude_latest.json 或 oneclick 输出> ts_ms=<...> gate_report=<OUTPUT_DIR/.../production_gate_report.json>

深度建议：
- <关键判断 1-3 条>
- <风险与边界 1-2 条>
- <下一步 1-3 条>
```

## 4) 交接胶囊（强制要求：让下一个模型无缝接手）

你可以要求我把“交接胶囊”同时输出为一段可复制文本，或落到 `docs/` 的某个文件里（如果模式允许写入）。

```
交接胶囊：
- 本次目标：
- 版本信息（repo git hash / release 版本 / build_info.json 如有）：
- 现状诊断（我确认了哪些事实）：
- 关键约束（OUTPUT_DIR、口径、禁止事项）：
- 我做了什么（含关键文件路径与变更点）：
- 我没做什么（刻意不碰的范围）：
- 如何验证（我实际跑了哪些检查/看了哪些产物路径）：
- 当前结论（GO/NO-GO/READY/HOLD 等）与证据（refs 指向）：
- 风险与回滚（如果要撤销，改哪些文件/恢复哪些配置）：
- 下一步建议（按优先级 1-3 条）：
```
