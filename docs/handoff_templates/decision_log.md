# Decision Log（决策日志模板）

用途：每次放量/策略大改/规则变更都必须留痕，给“下一支接手团队”直接复用。

## 元信息

- 日期（含时区）：
- 负责人：
- 变更类型：放量 / 策略改动 / 风控改动 / 运维改动 / 其他
- 影响环境：本地 / 测试 / 生产
- 目标档位/规模（如有）：

## 当时结论（裁判口径）

- decision_bundle.decision：
- decision_bundle.action：
- reasons（摘 3 条最关键的）：
- suggested_actions（按顺序列出）：

## 证据（必须可打开）

把 `decision_bundle.refs` 里最关键的路径列出来（相对 OUTPUT_DIR）：

- production_gate：
- error_budget：
- daily_reports：
- 其他：

## 风险与边界

- 这次变更最怕的 3 个失败模式：
- 对应的止血动作（最小动作，不做顺手优化）：

## 回滚点

- 回滚触发条件：
- 回滚入口（脚本/操作）：
- 回滚后验证方式（看哪些产物/报告）：

## 未解决问题（给下一班）

- TODO 1：
- TODO 2：
