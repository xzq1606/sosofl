# 做空理念与失败模式库（可落地版）

目的：让接手团队不仅“理解做空”，还知道在本项目里如何把理念落到：风控配置、门禁口径、止血动作与证据链。

## 1) 做空在这里到底是什么

在 quant-sosofl 里，“做空”不是一句口号，而是一个可执行的闭环：

- 信号/假设（为什么认为会跌）
- 仓位与风险预算（最多亏多少、最多承受多大回撤）
- 执行与成本（能否在预期成本下成交）
- 门禁与裁判（什么时候继续、什么时候冻结、什么时候止血）

## 2) 风险边界（必须写成硬约束）

以下边界应当能在配置/门禁/产物中找到落点：

- 预算边界：`configs/risk_policies/*` 与 `error_budget_report.json`（冻结/预算变化）
- 放量边界：Phase E 的 `decision_bundle.json`（`decision/action/suggested_actions`）
- 止血边界：`tools/ops_pause.py`（只暂停开仓，不做额外“顺手优化”）

## 3) 失败模式库（症状 → 验证 → 最小止血）

### 3.1 逼空/单边强势上行（短期不可逆）

- 典型症状：连续滑点恶化、频繁触发风控事件、PnL 快速恶化
- 你应该优先验证：\n  - `risk_events.jsonl` 是否出现 only-reduce/拒单/风险触发\n  - `cost_deviation_report.json` 是否显示成本偏差上升\n  - `decision_bundle.json` 是否进入 `NO_GO/FREEZE`，以及 reasons 指向哪条证据\n- 最小止血动作：只做 `decision_bundle.suggested_actions` 的最小动作；需要暂停开仓时使用 `ops_pause on`

### 3.2 趋势反转（信号失效）

- 典型症状：回撤持续扩大但没有“执行异常/成本异常”的证据，更多是方向错
- 你应该优先验证：\n  - 日报与归因：`tools/daily_status.py` 输出与 `daily_attribution.json`\n  - 与策略相关的 gate 报告是否提示“样本不足/稳健性不足/信号条件不再满足”\n- 最小止血动作：冻结变更（若进入 FREEZE）；不在同一窗口“边升档边改策略/参数”

### 3.3 流动性塌陷/盘口变薄（执行不可控）

- 典型症状：小单也明显滑点、撤单重试频繁、成交碎片化严重
- 你应该优先验证：\n  - `executor_events.jsonl` 的成交质量相关事件\n  - 执行质量/成本偏差相关报告（若启用）\n- 最小止血动作：按门禁给出的仓位系数/降档建议执行；必要时暂停开仓

### 3.4 交易所规则/接口变化（外生冲击）

- 典型症状：突然出现大量 API 错误、时间戳/签名问题、限频变化
- 你应该优先验证：\n  - `alerts.jsonl`、执行器日志、以及交易所变更监控文档 `docs/binance_change_watch.md`\n- 最小止血动作：先把系统恢复到“可控”（暂停开仓、保持 only-reduce），再处理兼容性

## 4) 和门禁/裁判的映射（接手团队必须会讲清楚）

当有人问“今天做不做、做多少、为什么”，答案必须能被下面三类产物支撑：

- 裁判：`decision_bundle.json`（最终口径）
- 证据：`refs` 指向的 gate 报告/日报/预算报告
- 运行态：`healthcheck.json` + 事件流（executor/risk/recon）

## 5) 一条硬原则（避免换人时出大事故）

任何时候如果 `decision_bundle` 指示 `NO_GO/FREEZE`：\n
- 不做额外优化\n
- 不做“顺手”策略改动\n
- 只做 `suggested_actions` 的最小动作\n
- 让证据链留痕（产物/报告/状态文件），不要口头对账
