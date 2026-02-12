---
name: "quant-oneclick"
description: "一键值守入口（bundle/status/resume/snapshot）与证据三元组。用户要“只看结论”、排查 pause_entries/ONLY_REDUCE、或要留痕对比 internal 24h 是否增长时调用。"
---

# Quant Oneclick（一键运维）

本技能把“线上 Phase E 的日常动作”收敛成固定入口，目标是：减少沙盒/引号导致的命令失败，让非研发也能靠“结论 + 证据三元组”做决策。

## 何时调用

- 用户要求“极简输出：结论 + 证据三元组”，不想看命令细节
- 线上出现 `pause_entries=true` / ONLY_REDUCE，需要判断能否恢复开仓
- 需要把“看状态 / 看结论 / 判定恢复 / 执行恢复”变成一键、可审计流程

## 你需要提供

- OUTPUT_DIR（默认 `/var/lib/quant-sosofl/phase_e_current`）
- 你希望的动作范围：只读 / 允许 `--apply`
- 如果要恢复开仓：你认可的前置门禁（默认 production_gate + healthcheck fresh）

## 默认原则（必须遵守）

- 只读优先：默认只跑只读工具；任何会改变线上状态的动作必须显式 `--apply`
- 证据最小化：只输出必要的三元组（路径 + ts_ms + gate report），不贴长日志
- 安全脱敏：不得输出任何 secrets；展示错误只给截断后的摘要

## 一键入口（服务器执行）

推荐路径（server-side）：

- 状态一行（只读）：`/opt/quant-sosofl/tools/oneclick_status.py`
- 结论一行 + 证据三元组（只读）：`/opt/quant-sosofl/tools/oneclick_conclude.py`
- 恢复开仓判定（默认只读，带 `--apply` 才执行）：`/opt/quant-sosofl/tools/oneclick_resume.py`
- 汇总一键（A：极简+建议）：`/opt/quant-sosofl/tools/oneclick_bundle.py`
- 只读快照留痕（落盘到 snapshots）：`/opt/quant-sosofl/tools/oneclick_snapshot.py`
- 只读快照对比（判断 internal 是否继续增长）：`/opt/quant-sosofl/tools/oneclick_snapshot_diff.py`

## 输出格式

必须保持固定结构（A：极简 + 建议）：

- 结论：一行
- 证据三元组：一行（conclude/ts_ms/gate_report）
- internal 24h：一行（INTERNAL24H：近 24h internal only-reduce 计数与 latest_ts）
- 深度建议：1-3 条（关键判断/风险边界/下一步）

## 推荐值守用法（只读）

- 极简结论（含 internal 24h 一行）：`python /opt/quant-sosofl/tools/oneclick_bundle.py --output-dir "$OUTPUT_DIR" --format text --no-run-conclude`
- 留痕快照（用于交接/复盘对比 internal 是否继续增长）：`python /opt/quant-sosofl/tools/oneclick_snapshot.py --output-dir "$OUTPUT_DIR" --tag duty`
- 对比最近两份快照（确认 internal 是否还在涨）：`python /opt/quant-sosofl/tools/oneclick_snapshot_diff.py --output-dir "$OUTPUT_DIR"`

## 常见处置建议（按优先级）

- `pause_entries=true` 且 `BINANCE_PRIVATE_PROBE ok=true`：优先用 `oneclick_resume` 判定是否允许恢复，再决定是否 `--apply`
- 出现 `BINANCE_CALL_FAILED`：先区分“查询类可忽略错误”与“下单/撤单类阻断错误”，阻断错误一律不恢复开仓
- `PLAN_EXECUTOR_SKIPPED cooldown_same_plan_hash`：说明短期不会增加样本；恢复开仓的目标是让系统产生有效执行样本而非立刻升档
