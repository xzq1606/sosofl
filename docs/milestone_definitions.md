# 里程碑定义（M0–M13）

本文是唯一权威的“编号口径”。M0–M8 与仓库现有 gate 保持一致；M9–M13 为顺延新增的后续能力里程碑。

## M0–M8（与现有 gate 一致，不改编号）

- M0：文档与可追溯性（schema_doc / checklist_doc / manifest）
- M1：资金与 PnL 产物（live_pnl_snapshot / live_pnl_daily）
- M2：对账产物（reconciliation_report）
- M3：风控产物（risk_policy + risk_events）
- M4：健康检查（healthcheck）
- M5：策略与系统验收门槛（m5_gate / milestone_check）
- M6：Soak 稳定运行（m6_soak_check / m6_soak_runner）
- M7：生产级风控配置检查（m7_risk_policy_check）
- M8：生产运维准入（m8_ops_check；production_gate 会聚合 M5–M8）

执行口径建议：
- M0–M5：`python tools/milestone_check.py` 或 `python tools/m5_gate.py`
- M5–M8：`python tools/production_gate.py`（可用 `--m6-cfg` 选择 smoke/2h/3h/24h）

## M9–M13（顺延新增）

- M9：盈利验证稳健化（walk-forward + stable whitelist）
- M10：资金分配升级（风险预算）
- M11：执行仿真闭环（paper/sim executor 与执行质量证据）
- M12：真实执行闭环（OMS + STOP + recon diff + SOP 可复现）
- M13：全自动无人值守运行（守护 + 定时 gate + 自动止血 + 告警）
