# C. 门禁与 Phase E 裁判（证据链）

目标：能在 30 分钟内回答三件事：现在能不能升档、为什么、下一步做什么；并能沿 `refs` 找到证据。

## 门禁与裁判的入口

- 聚合门禁：`tools/production_gate.py`
- 高频自检：`tools/fast_gate.py`
- Phase E 裁判汇总：`tools/phase_e_pipeline_controller.py`

## 你只需要读的核心产物（OUTPUT_DIR）

- `decision_bundle.json`：唯一裁判（最终口径）
- `decision_summary.md`：可复述摘要
- `acceptance_runs/<run_id>/production_gate_report.json`：安全证据
- `error_budget_report.json`：冻结/预算变化的输入

## decision_bundle 读法（10 秒定位）

- `decision`：`GO | NO_GO | FREEZE`
- `action`：`CONTINUE | HOLD | BLOCK`
- `reasons[]`：为什么不是 GO（可直接复述）
- `suggested_actions[]`：下一步最小动作（按它做，不做“顺手优化”）
- `refs{...}`：证据链路径（按路径打开具体报告）

## 验收清单

1) 你能解释 `GO/NO_GO/FREEZE` 的差别，以及 FREEZE 不是停跑  
2) 你能从 `refs` 打开至少一份 gate 报告并解释 failed 项  
3) 你能把“为什么不能升档”用 reasons 复述出来，而不是凭感觉
