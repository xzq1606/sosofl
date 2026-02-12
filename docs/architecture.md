# QuantSoSoFl 架构设计（模块与数据流）

## 1. 系统边界

- 本系统负责：生成策略候选与执行计划、执行与风控、对账、产物落盘、门禁验收、运维处置与留痕
- 不负责：收益优化本身（收益是策略迭代结果，工程保证“可验证与可放量”）

## 2. 架构总览（文本版架构图）

- systemd（Phase E 产线）：常驻 + 多个 timer 驱动的“无人值守闭环”
  - 常驻：`run_executor_loop.py`（持续产出 health/risk/recon/pnl 等运行态证据）
  - 定时：`tools/production_gate.py` / `tools/daily_status.py` / `tools/phase_e_status_snapshot.py` / `tools/phase_e_pipeline_controller.py` 等
  - 统一口径：`decision_bundle.json`（Phase E 的最终裁判：是否止血/是否升档/为什么）
- 执行回路：`run_executor_loop.py` → `run_executor.py`
  - 输入：execution_plan（显式 `EXECUTION_PLAN` 或 `OUTPUT_DIR` 内的最新 plan）
  - 约束：risk_policy/profile 约束风险预算；异常进入 ONLY_REDUCE
  - 输出：health/risk/recon/alerts/pnl 等产物
- 门禁与验收：`production_gate` 读取产物与配置 → GO/NO-GO + 留痕
- 报表与统计：accountant/状态汇总工具读取产物 → 运营可见

## 3. 模块划分与责任边界

### 3.1 入口层（wiring）

- `run_*.py`：仅负责参数/环境装配、调用核心模块，不承载隐式副作用

### 3.2 核心逻辑层（src/）

- 执行：下单/撤单/only-reduce/节流
- 风控：限额、仓位约束、模式切换
- 对账：open_orders/positions 差异检测与严重度判断
- 记账：PnL 快照与日报生成

### 3.3 运维与门禁层（tools/）

- 门禁：只读产物 + 配置，输出验收结论与留痕
- 运维：ops_pause、事故包生成、通知、自检与修复

## 4. 核心输入与产物

- 统一根：`OUTPUT_DIR`
- 核心输入：`risk_policy.json`、`configs/profiles/*.json`、`execution_plan_*.csv`、`manifest.json`
- 核心产物：`healthcheck.json`、`risk_events.jsonl`、`reconciliation_report.jsonl`、`alerts.jsonl`、`live_pnl_snapshot.jsonl`、`live_pnl_daily.csv`、`acceptance_runs/*`
