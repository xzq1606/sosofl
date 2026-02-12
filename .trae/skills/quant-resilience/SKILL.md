---
name: "quant-resilience"
description: "韧性演练与故障注入（网络抖动/限频/对账异常/only-reduce 流转）。当用户要做演练、排查恢复策略或固化演练门禁时调用。"
---

# Quant Resilience（韧性演练）

## 何时调用

- 需要设计/执行一次韧性演练（M11/M12 类）：弱网、API 抖动、限频、对账差异
- 需要验证系统在异常下能“止血→降级→恢复”，并留下证据链
- 需要把演练变成自动化 runner + 可验收门禁

## 你需要提供

- 演练目标：验证什么（例如：进入 ONLY_REDUCE、撤单、恢复 NORMAL）
- 环境：testnet / mainnet dryrun（优先 testnet）
- 允许的扰动方式：只读回放 / 人工触发 / 脚本触发

## 助手应做

- 优先复用仓库现有 drill/runner/check：m11/m12/m5 相关工具（如果存在）
- 把演练拆成三段：触发条件 → 预期系统行为 → 验证证据（产物/事件/门禁输出）
- 产出“最小可重复”的演练步骤与自动化脚本建议
- 需要固化时，建议新增/调整 gates，避免只靠人工判断

## 交付内容

- 演练脚本或执行步骤（可复现、可回放）
- 验证项清单（对应 events/health/recon/risk 的字段）
- 复盘建议（哪些指标应纳入长期监控/告警）

## 参考

- 运维与止血工具：`tools/ops_pause.py`、`tools/auto_remediate.py`
- 门禁聚合入口：`tools/production_gate.py`

