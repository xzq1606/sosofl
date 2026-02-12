# 产物索引（Artifacts）

目的：把“生成什么、在哪里、由谁生成、用来干什么”一次说清楚。排障/交接/验收时优先从这里开始定位。

## 核心目录与口径

- 运行产物根目录：`OUTPUT_DIR`
- 裁判口径：`decision_bundle.json`（结论必须能被 `refs` 指向的文件支撑）

## 运行态（必须看）

- `healthcheck.json`
  - 用途：确认系统是否在跑、模式/严重度/暂停开仓状态
  - 生成方：执行与监控链路（见运维与 Phase E 文档）
- `ops_state.json`（或 state dir 下等价文件）
  - 用途：止血开关（通常是暂停开仓/只减仓等）
  - 生成方：`tools/ops_pause.py`

## 裁判与门禁（结论 + 证据）

- `decision_bundle.json`
  - 用途：每天/每次放量的最终决策封装（decision/action/reasons/suggested_actions/refs）
  - 生成方：`tools/production_gate.py`、Phase E 相关 gate/controller
- `production_gate_report.json`（名称可能按实现带时间戳/目录层级）
  - 用途：生产门禁报告（GO/NO-GO + reasons）
  - 生成方：`tools/production_gate.py`
- `error_budget_report.json`
  - 用途：预算/冻结判定依据（是否触发冻结、预算变化）
  - 生成方：预算与风控链路（见 Evidence）

## 事件流（定位执行/风控/对账问题）

- `executor_events.jsonl`
  - 用途：下单/成交/撤单/重试/执行质量线索
- `risk_events.jsonl`
  - 用途：only-reduce、风控模式切换、风控触发原因
- `reconciliation_report.jsonl`
  - 用途：对账与状态一致性（仓位/订单/余额）

## 报表（日报/归因/成本）

- `custom_reports/daily_status.json`
  - 用途：日报快照（用于日常阅读与核验）
  - 生成方：`tools/daily_status.py`
- `daily_attribution.json` / `cost_deviation_report.json`
  - 用途：归因/成本偏差（用来判断“方向错”还是“执行坏”）

## 计划（Pipeline → Executor）

- `execution_plan_YYYYMMDD.csv`
  - 用途：当日执行计划
  - 生成方：计划生成链路（Pipeline）

## 注意

- 产物文件名/目录层级可能随 profile 或执行模式变化；以 `decision_bundle.refs` 指向路径为准。
