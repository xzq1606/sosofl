---
title: Trae GPT-5.2 Max 作业手册
---

# Trae GPT-5.2 Max 作业手册（quant-sosofl）

目的：让“在 Trae 里运行的 GPT-5.2 Max”稳定、低摩擦地推进任务：少来回、少口径漂移、默认能交接、默认写文档。

## 1) 三条硬约束（任何模式都必须遵守）

- 真相层只认 `OUTPUT_DIR` 产物（不要用日志/口头描述替代）
- 结论必须可审计：输出要能指回具体文件路径与时间戳
- 只要有代码/配置变更，必须同步更新 docs（至少 1 个 runbook/ADR）+ `docs/handover/14_recent_changes_YYYY-MM-DD.md`，qa_check 会默认强制（缺一即失败）

## 2) 模式选择（写清楚，避免误操作）

- 只读：只查事实与定位（默认）
- 文档：只改 docs（不改代码）
- 实现：改代码/配置并自测
- 线上：只在明确授权下执行带副作用动作（例如 `ops_pause off`、升档写盘）

推荐写法（用户只要一句话就够）：

```
模式：只读/文档/实现/线上。目标：<一句话>。验收：<看到什么就算完成>。
```

## 3) Trae / MCP 优先策略（减少沙盒摩擦）

当需要在服务器拿到结论与证据链时，优先用 MCP 的只读 oneclick 工具（返回 JSON，不需要手写 ssh 命令）：

- `oneclick_bundle`（首选）：一次拿 status + conclude + resume_check
- `oneclick_status` / `oneclick_conclude` / `oneclick_resume_check`（拆分场景）

## 4) 默认工作流（GPT-5.2 Max 的“最短闭环”）

1) 先跑一键汇总（拿事实与证据链）：
   - `python -m tools.quantctl oneclick bundle --output-dir $OUTPUT_DIR`
2) 再决定是否需要更深排障（只读）：
   - `healthcheck.json` 是否新鲜？`pause_entries` 是否被打开？
   - `decision_bundle.json`/门禁报告是否解释当前状态？（bundle 会在存在时把 decision/action 纳入输出）
   - `reconciliation_report.jsonl` 是否健康？（bundle 会在存在时输出 recon_ok，并给出 recon_report 路径）
3) 如需改动（实现/文档模式）：
   - 改动 + 自测（`python -m tools.qa_check`）
   - 文档同步（runbook + recent_changes）
4) 输出交付（默认 A 模式 + 交接胶囊）：
   - 结论 + 证据三元组
   - 风险与回滚
   - 下一步（1-3 条）

## 5) A 模式输出格式（必须稳定）

```
结论：
- <一句话结论>

证据三元组：
- conclude=<...> ts_ms=<...> gate_report=<...>

深度建议：
- <关键判断 1-3 条>
- <风险与边界 1-2 条>
- <下一步 1-3 条>
```

## 6) 交接胶囊（任务结束默认附带）

- 本次目标：
- 现状诊断（确认了哪些事实）：
- 我做了什么（关键入口/文件）：
- 我没做什么（刻意不碰的范围）：
- 验证（跑了什么/看了哪些产物路径）：
- 结论与证据三元组：
- 风险与回滚：
- 下一步（按优先级 1-3 条）：
