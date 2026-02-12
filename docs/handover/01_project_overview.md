# 项目概况文档（quant-sosofl）

## 元信息

- 文档编号：HANDOVER-01
- 文档名称：项目概况
- 版本号：v1.1
- 最后更新：2026-02-03
- 适用范围：开发/测试/生产
- 仓库版本：以 `OUTPUT_DIR/build_info.json` 为准
- 维护人/交接人：TBD

## 1. 项目名称、版本号、当前阶段

- 项目名称：quant-sosofl
- 版本号：以 git commit 与 `build_info.json` 为准（生产运行时可从 `OUTPUT_DIR/build_info.json` 追溯）
- 当前阶段：Testnet 可运行 + 生产交付纳管/门禁体系已固化；策略侧持续迭代中（以 gates 结果为准）

## 2. 核心功能模块清单（简要）

- Pipeline（选币/回测/生成执行计划）
  - 入口：`run_daily_pipeline.py`
  - 核心产物：`execution_plan_YYYYMMDD.csv`、`runs/<run_id>/...`
- Executor（执行与风控）
  - 入口：`run_executor_loop.py` → `run_executor.py`
  - 产物：`healthcheck.json`、`executor_events.jsonl`、`risk_events.jsonl`、`reconciliation_report.jsonl`
- Risk & Reconciliation（风险与对账）
  - 风险策略：`configs/risk_policy.json` / `configs/risk_policy_prod.json`
  - 行为：ONLY_REDUCE/HALT/撤单/补挂 STOP 等
- Reporting（日报/归因/成本偏差）
  - 日报：`tools/daily_status.py` → `daily_status.json`/`daily_status_simple.md`
  - 归因：`tools/daily_attribution.py` → `daily_attribution.json`
  - 成本偏差：`tools/cost_deviation_report.py` → `cost_deviation_report.json`
- Strategy Modules（策略模块：产物→门禁→规模）
  - 核心原则：策略先出产物与门禁，最终通过 execution_plan 落地规模（可审计）
  - Pump-Fade（自动做空）产物：
    - `pump_fade_canary.json/csv`（候选 + eligible + NO-GO reasons）
    - `pump_fade_stability_matrix.json/csv`（稳健性矩阵）
    - `pump_fade_gate_report.json`（门禁：ok/reasons/decision_weight_mult）
  - 模板：见 `docs/strategy_module_template.md`
- Gates（验收/准入门）
  - 聚合准入：`tools/production_gate.py`（可通过 profile 开启/关闭 M9–M14）
  - 里程碑聚合：`tools/milestone_check.py`
- Ops（纳管/告警/自愈/止血）
  - systemd：`deploy/systemd/*`
  - 告警：`tools/alerts_summary.py` + notifier
  - 止血：`tools/ops_pause.py`、`tools/flatten_all_positions.py`

## 3. 技术架构图与技术栈

### 3.1 架构图（Mermaid）

```mermaid
flowchart LR
  subgraph Host[单机/服务器]
    SD[systemd / supervisor] --> LOOP[run_executor_loop.py]
    SD --> DS[daily_status timer]
    SD --> AG[fast_gate / production_gate]
  end

  PIPE[run_daily_pipeline.py] --> PLAN[execution_plan_YYYYMMDD.csv]
  LOOP --> EXE[run_executor.py]
  EXE --> OUT[OUTPUT_DIR 产物: health/risk/recon/events/pnl]
  OUT --> GATE[production_gate/milestone_check]
  OUT --> REPORT[daily_status + attribution + cost_deviation]
  REPORT --> OPS[alerts/notifier/auto_remediate]
```

### 3.2 技术栈

- 语言：Python（仓库以 `python` + `unittest` 为主）
- 关键依赖：`pandas==2.3.3`、`binance-futures-connector==4.1.0`（见 [requirements.txt](file:///e:/quant-sosofl/requirements.txt)）
- 部署纳管：systemd（Linux），Windows 任务计划（脚本在 `scripts/`）
- 日志与产物：JSON/JSONL/CSV 落盘，统一在 `OUTPUT_DIR` 下
- 静态检查：Pyright（见 [pyrightconfig.json](file:///e:/quant-sosofl/pyrightconfig.json)）

## 4. 里程碑与关键时间节点

- 里程碑定义：见 [milestone_definitions.md](file:///e:/quant-sosofl/docs/milestone_definitions.md)
- 里程碑聚合入口：`python tools/milestone_check.py`
- 推荐发布链（分钟级→小时级→长跑级）：见 [production_chain_sop.md](file:///e:/quant-sosofl/docs/production_chain_sop.md)
- 后续路线图：见 [project_roadmap.md](file:///e:/quant-sosofl/docs/project_roadmap.md)

## 变更记录

| 日期 | 版本 | 变更人 | 说明 |
|---|---:|---|---|
| 2026-01-19 | v1.0 | SOSOFL | 初始化交接版 |
| 2026-02-03 | v1.1 | SOSOFL | Pump-Fade 产物→门禁→日报→升档机判闭环；dry-run 证据隔离；新增策略模块模板与接手验收清单 |
