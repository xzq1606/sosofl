# Phase E 交接演练模板（不需要真实下单）

目标：在交接会上或交接后 24h 内，让接手团队独立完成“判定→止血→恢复”的闭环，并留存证据。

## 0) 演练前置（必须满足）

- 已确认 `OUTPUT_DIR` 指向 Phase E 当前目录（示例：`/var/lib/quant-sosofl/phase_e_current`）
- 能访问 OUTPUT_DIR 并读取产物文件（至少能读 `decision_bundle.json` 与 `ops_state.json`）

## 1) 演练步骤（建议 10–15 分钟）

### Step 1：读取最终口径（判定）

- 打开 `decision_bundle.json`，记录以下字段到会议纪要：\n
  - `decision/action`\n
  - `reasons`（最多 5 条）\n
  - `suggested_actions`（最多 5 条）\n
  - `refs.production_gate_report`、`refs.daily_summary`（如存在）

验收：接手同学能用 1 分钟讲清“现在是否允许升档/为什么/下一步做什么”。

### Step 2：执行止血（不改仓位，只停开仓）

- 执行动作：`python -m tools.ops_pause on --reason \"handover_drill\"`
- 验证结果：打开 `ops_state.json`，确认：\n
  - `pause_entries=true`\n
  - `reason=handover_drill`\n
  - `ts_ms` 已更新

验收：止血动作可复现、可落盘、可审计。

### Step 3：恢复开仓（解除止血）

- 执行动作：`python -m tools.ops_pause off --reason \"handover_drill_done\"`
- 验证结果：打开 `ops_state.json`，确认：\n
  - `pause_entries=false`\n
  - `last_reason` 已更新（可选）

验收：系统能从止血状态恢复，且原因可追溯。

## 2) 证据留存（交接签字所需）

把以下内容贴到会议纪要或签字表附录：

- `decision_bundle.json` 摘要（decision/action/reasons/suggested_actions/refs）
- `ops_state.json` 止血前后两个版本的片段（或截图）
- 演练执行时间窗口（开始/结束时间）

## 3) 常见失败与处置

- 找不到 `decision_bundle.json`：说明 pipeline/controller 未产出或 OUTPUT_DIR 指错；先修产物推进再演练
- `ops_pause` 无效：说明 OUTPUT_DIR 未对齐或权限不够；先确认 ops_state.json 写入路径与权限

