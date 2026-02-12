# 术语表（Glossary）

目的：让人和模型对同一个词的理解一致，避免“口头口径”导致的误操作。

## 核心词

- OUTPUT_DIR：运行产物根目录。所有验收/排障优先以这里的产物为准。
- decision_bundle：裁判口径封装（decision/action/reasons/suggested_actions/refs）。
- refs：证据链指针（相对 OUTPUT_DIR 的路径集合），用于把结论落到可打开文件上。
- gate（门禁）：对“是否能做、做多少、是否升档”的判定逻辑与报告产物。
- Phase E：放量/升档阶段的控制面与裁判体系（含 dry_run/pause_entries/execute_plan 等）。

## 风险相关

- freeze（冻结）：进入不可推进状态；优先停止开仓并保持证据链留痕，等待恢复条件满足。
- only-reduce：只允许减仓/平仓，不允许增加风险敞口。
- stoploss / 止血：最小化动作的应急处置（通常只暂停开仓，不做顺手优化）。

## 运行相关

- profile：一组运行参数与环境覆盖（常见于 Phase E/策略档位选择）。
- healthcheck：运行健康快照（是否在跑、是否落后、当前模式/严重度等）。

## 建议使用方式

任何需要“对外解释/交接/回滚”的口径，优先引用：

- `decision_bundle.json`（结论）
- `refs` 指向的 gate 报告/预算报告/日报（证据）
