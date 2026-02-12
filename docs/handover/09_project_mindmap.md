# 项目全景思维导图（quant-sosofl）

## 适用范围与口径

- 本文档用于“交接会议对齐 + 新人快速建立全景”，不替代详细设计与 runbook
- 所有结论以仓库代码、配置与 `OUTPUT_DIR` 产物为准；对未知的服务器事实/策略参数不做臆测

## 1) 项目全景思维导图（Mermaid）

```mermaid
mindmap
  root((quant-sosofl))
    运行形态
      Linux(systemd)
        常驻
          run_executor_loop.py
        定时
          daily_gate
          daily_status
          status_snapshot
          error_budget
          capital_readiness
          auto_upgrade/auto_rollback
          alert_notifier
      Windows(任务计划/脚本)
        autorun_24x7.ps1
        watchdog_executor_loop.ps1
    数据与产物(OUTPUT_DIR)
      核心输入
        execution_plan_*.csv
        configs/profiles/*.json
        configs/risk_policies/*.json
        manifest.json/build_info.json
      核心真相产物
        healthcheck.json
        risk_events.jsonl
        reconciliation_report.jsonl
        executor_events.jsonl
        oms_state.json
        live_pnl_snapshot.jsonl
        alerts.jsonl
        acceptance_runs/*/production_gate_report.json
      报表
        daily_status.json
        daily_attribution.json
        cost_deviation_report.json
    策略与计划生成
      Pipeline(选币→筛选→锁参→发布)
        run_daily_pipeline.py
        phase_e_pipeline_controller.py
        phase_e_strategy_refresh.py
        phase_e_plan_publish.py
      核心策略样例
        TrendShort
        TrendShort+ExpiryOverlay
    执行与交易(Executor)
      run_executor.py
      run_executor_loop.py
      下单/撤单
      限频/时间漂移/探针
    风险控制
      风险策略(risk_policy)
        max_total_notional
        计划外持仓处理
        最大回撤/红线
      风险模式
        NORMAL
        ONLY_REDUCE(止血)
        HALT(熔断)
      人工止血开关
        tools/ops_pause.py
      自动止血/自愈
        tools/auto_remediate.py
    门禁与证据链(Gates)
      tools/fast_gate.py
      tools/production_gate.py
      tools/milestone_check.py
      证据链落盘
        acceptance_runs/
        daily_reports/
    运维与交付
      deploy/systemd/*
      deploy/bootstrap/*
      docs/ops_runbook.md
      docs/server_phase_e_deploy.md
```

## 2) 架构与数据流（1 页速读）

- 执行主线：`run_executor_loop.py` 周期调用 `run_executor.py`，读取执行计划与风险策略，在交易所侧执行并落盘产物（统一根 `OUTPUT_DIR`）。架构边界说明见 [architecture.md](file:///e:/quant-sosofl/docs/architecture.md)。
- 门禁主线：`tools/production_gate.py` 只读 `OUTPUT_DIR` 产物 + 配置，输出 GO/NO-GO，并把证据链写入 `acceptance_runs/<run_id>/production_gate_report.json`（用于“可审计放量”）。
- Pipeline 主线（Phase E 推荐形态）：`phase_e_pipeline_controller.py` 统一编排筛选/锁参/发布/门禁/止血与升档（具体开关见部署手册 [server_phase_e_deploy.md](file:///e:/quant-sosofl/docs/server_phase_e_deploy.md)）。

## 3) 核心策略逻辑（以仓库现有“可定位策略”为准）

- 策略实现位置：`src/strategies/*`（策略只负责“目标持仓/目标敞口”，不直接负责下单）。
- 示例：`TrendShortExpiryOverlayStrategy` = `TrendShortStrategy` + “期权到期窗口风险覆盖层”
  - 基础信号来自 `TrendShortStrategy`
  - 叠加层读取到期日历与 48h 窗口特征，并对目标仓位施加倍率（0–2）用于降/升风险敞口
  - 代码见 [trend_short_expiry_overlay.py](file:///e:/quant-sosofl/src/strategies/trend_short_expiry_overlay.py)

## 4) 风控/止血的事实口径（交接会议必须对齐）

- “是否允许开新仓”以 `pause_entries` 为准（来源可能是健康检查与 ops 手工止血两路合并）。
  - 人工止血：`tools/ops_pause.py on|off` 写入 `ops_state.json`（见 [ops_pause.py](file:///e:/quant-sosofl/tools/ops_pause.py)）。
  - 执行风险模式：`risk_events.jsonl` 的 `new_mode`（NORMAL/ONLY_REDUCE/HALT）是最终风险状态证据。
- “gate=GO 并不等于在交易”：gate 只验证产物/规则；若 `pause_entries=true` 或 `ONLY_REDUCE`，系统会刻意不产生新订单，这是安全设计。

