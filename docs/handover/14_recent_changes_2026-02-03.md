# 近期关键变更与接手验收清单（2026-02-03）

目标：让接手团队在不阅读代码的前提下，快速确认系统“能跑、能门禁、能回滚、证据链完整”，并明确本次变更的影响面。

## 1. 本次变更摘要（你需要知道的）

### 1.1 Pump-Fade（自动做空）已从“研究”走到“产物→门禁→日报→升档”闭环

新增/强化产物（OUTPUT_DIR 根目录）：
- `pump_fade_canary.json/csv`：候选清单 + eligible + NO-GO reasons
- `pump_fade_stability_matrix.json/csv`：稳定性矩阵（跨 interval/cost/universe）
- `pump_fade_gate_report.json`：门禁结论（ok/reasons/decision_weight_mult）

### 1.2 门禁结论已进入“规模口径”与“升档机判”

- execution_plan 会写入 Pump-Fade 门禁字段：
  - `PumpFadeGateOk / PumpFadeDecisionWeightMult / PumpFadeAppliedWeightMult`
- M16 升档检查（`m16_phase_e_upgrade_gate`）会要求：
  - `pump_fade_gate_report.json` 存在、ok=true、且 ts_ms 落在当天窗口内

### 1.3 dry-run 不再覆盖真实执行证据

- `tools.execute_plan` 在 dry-run 时默认写入 `execute_plan_result_dry_run.json`
- `execute_plan_result.json` 保留给真实执行（dry_run=false）作为 Phase E/M9/成本口径等的证据
- 如确需覆盖，设置 `ALLOW_DRY_RUN_OVERWRITE=YES`

### 1.4 Phase E “唯一裁判口径”已固化（decision_bundle）

- 新增最终口径文件：`decision_bundle.json`\n
  - `decision`：`GO | NO_GO | FREEZE`\n
  - `action`：`CONTINUE | HOLD | BLOCK`\n
  - `reasons`：最终结论原因（可直接复述）\n
  - `suggested_actions`：下一步最小动作（例如 `DO_NOT_UPGRADE/CONTINUE_SOAK/HOLD_UPGRADE`）\n
  - `refs`：证据链路径（production_gate/daily_gate/m17 等报告）
- 目的：避免 `production_gate` 与 `daily_gate` 判定割裂；接手团队所有“能否升档/为何不升/下一步做什么”的解释以该文件为准。

## 2. 接手团队验收清单（30 分钟）

### 2.1 产物是否齐全（必须）

在 OUTPUT_DIR 目录确认存在：
- `pump_fade_canary.json`
- `pump_fade_stability_matrix.json`
- `pump_fade_gate_report.json`
- `execution_plan_YYYYMMDD.csv`
- `decision_bundle.json`

### 2.2 Pump-Fade 门禁是否可机判（必须）

检查 `pump_fade_gate_report.json`：
- `ok` 有明确布尔值
- `reasons` 在 ok=false 时有解释
- `decision_weight_mult` 有明确值（通常 1.0 或 0.0；也可用中间值做“降档权重”）

### 2.3 execution_plan 是否携带可审计字段（必须）

打开 `execution_plan_YYYYMMDD.csv`：
- 存在列：`PumpFadeGateOk / PumpFadeDecisionWeightMult / PumpFadeAppliedWeightMult`
- 若当日 Pump-Fade NO-GO：`PumpFadeDecisionWeightMult=0` 且对应模块的仓位应被缩放到 0（或按策略约定的降级模式）

### 2.4 M16 升档机判是否纳入 Pump-Fade（必须）

运行 M16（或检查 `m16_phase_e_upgrade_report.json`）：
- `checks.pump_fade_gate.ok=true`
- `checks.pump_fade_gate.present=true`

### 2.5 Phase E 口径是否可复述且可追溯（必须）

打开 `decision_bundle.json`，确认：

- `decision/action` 有明确值
- `reasons` 在 NO_GO/FREEZE 时可解释（最多 5 条即可）
- `refs` 中能追溯到对应证据文件路径（至少包含 production gate 或 daily_summary 其一）

## 3. 运行注意事项（避免误判）

- 若看到 `execute_plan_result_dry_run.json`，不要用它替代 `execute_plan_result.json` 做升档/盈利/成本口径判断。
- 如果 pipeline / Phase E 在不同主机跑，确保“发布产物”同步到 Phase E 消费的 OUTPUT_DIR 根目录。

## 4. 对后续新增策略的要求（统一模板）

新增策略建议遵循同一产物契约：
- candidates（候选）
- stability matrix（稳健性矩阵）
- gate report（门禁结论，包含 decision_weight_mult）

模板文档：`docs/strategy_module_template.md`
