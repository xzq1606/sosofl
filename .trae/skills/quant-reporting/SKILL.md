---
name: "quant-reporting"
description: "报表与口径（daily_status/attribution/cost_deviation/PnL 产物）。当用户排查日报异常、口径对不上或需要新增报表字段时调用。"
---

# Quant Reporting（报表与口径）

## 何时调用

- 日报缺字段/内容异常：daily_status_simple.md、daily_status.json、daily_attribution.json
- 归因覆盖率下降、费用/滑点偏差异常、口径漂移需要定位
- 需要新增报表字段/指标，并把它变成可验收的产物与门禁证据

## 你需要提供

- OUTPUT_DIR（或 reports/）路径与目标日期
- 相关产物样本文件名（可脱敏）：daily_status / attribution / cost_deviation / pnl snapshot
- 你认为“正确口径”的期望值或计算规则（哪怕是文字）

## 助手应做

- 明确“事实源”文件：哪些字段从哪个产物来，如何聚合到日报
- 分离“计算问题 vs 数据断档”：先检查输入数据时间推进，再检查算法与假设
- 给出可复现的本地验证步骤（尽量无网络依赖）
- 需要落地为准入门槛时，联动 gates：把阈值固化到 profile/acceptance 配置

## 交付内容

- 问题定位结论（1-3 条，指向具体产物字段/时间窗口）
- 修复建议（代码/配置/数据三类分别说明）
- 回归验证命令（生成产物 + 读取验证）

## 参考

- 运维手册“归因与成本偏差”：`docs/ops_runbook.md`
- 架构产物列表：`docs/architecture.md`

