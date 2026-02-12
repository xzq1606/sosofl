# 代码结构说明（quant-sosofl）

## 元信息

- 文档编号：HANDOVER-03
- 文档名称：代码结构说明
- 版本号：v1.0
- 最后更新：2026-01-19
- 适用范围：开发/测试/生产
- 仓库版本：git=821efde6c3a90d07116bde852546537b41e77aef
- 维护人/交接人：TBD

## 1. 项目目录结构（关键子目录）

- `src/`：核心逻辑（策略/回测/数据模型/会计核算等）
- `tools/`：门禁、验收、运维、维护脚本（以“读产物→输出结论/证据”为主）
- `configs/`：风控策略、验收阈值、profiles（smoke/prod/rollout）
- `deploy/`：systemd、logrotate、bootstrap（生产交付）
- `scripts/`：Windows / Linux 的一键入口与任务计划脚本
- `tests/`：单元测试（`python -m tools.qa_check` 会跑）
- `docs/`：文档（本交接套件位于 `docs/handover/`）
- `reports/`：产物目录（开发默认；生产为 `OUTPUT_DIR` 的软链）

## 2. 核心模块代码位置说明

- Pipeline
  - `run_daily_pipeline.py`：入口装配
  - `run_universe_rank.py`：选币/排名
  - `run_execution_plan.py`：生成执行计划
- Phase E 控制面（生产无人值守编排）
  - `tools/phase_e_pipeline_controller.py`：刷新→门禁→决策→（可选）止血/升档
  - `tools/phase_e_plan_publish.py`：生成/发布 `execution_plan_*`
  - `tools/phase_e_strategy_refresh.py`：筛选→锁参→发布（间接触达 plan_publish）
- Executor（执行主链）
  - `run_executor_loop.py`：循环调度
  - `run_executor.py`：单次执行（下单/撤单/对账/风控/产物落盘）
- Gates（验收）
  - `tools/fast_gate.py`：分钟级自检
  - `tools/production_gate.py`：聚合准入门（含 M5/M6/M7/M8，按 profile 可选 M9–M14）
  - `tools/milestone_check.py`：里程碑聚合口径
- Reporting（日报/归因/成本偏差）
  - `tools/daily_status.py`、`tools/daily_attribution.py`、`tools/cost_deviation_report.py`

## 3. 重要类/函数/产物（高频定位入口）

- 产物写入：多数工具以 JSON/JSONL/CSV 落盘为准，见 [event_schema.md](file:///e:/quant-sosofl/docs/event_schema.md)
- 环境契约：`tools/runtime_env.py`（profile/env overlay、OUTPUT_DIR/LOCK_DIR）
- 单实例锁：`tools/single_instance.py`（避免重复进程）
- 监督器：`tools/supervisor.py`（纳管 loop、gate、通知、自愈）
- Phase E 最终口径：`decision_bundle.json`（由 pipeline_controller 生成；refs 指向证据链）

## 4. 代码规范（项目约定）

- 不在日志/文档中输出任何 secrets（API key/token/chat_id 等）
- 产物全部写入 `OUTPUT_DIR`，禁止硬编码 `reports/`
- JSONL 为 newline-delimited JSON，单行一条事件，便于 tail/grep 与回放
- Gate/Check 工具尽量只读产物与配置，输出 GO/NO-GO 并留痕
- 合并前最低要求：`python -m tools.qa_check` 通过

## 变更记录

| 日期 | 版本 | 变更人 | 说明 |
|---|---:|---|---|
| 2026-01-19 | v1.0 | SOSOFL | 初始化交接版 |
