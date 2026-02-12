# Phase E 每日检查清单（5 分钟版）

目标：不做深度排障，只回答三件事：系统在跑吗？在止血/冻结吗？今天可考虑升档吗？

## 1) 系统在跑吗（产物是否更新）

- `healthcheck.json`：`ts_ms` 近期更新\n
- `acceptance_runs/`：最近是否新增 run 目录\n
- `alerts.jsonl`：最近是否持续写入（有无 CRITICAL）\n
- `live_pnl_daily.csv`：是否有最新日期

任一缺失：先按 runbook 排查 timer/service/权限/磁盘/网络。

## 2) 是否冻结/止血（冻结=禁止升档）

- `error_budget_report.json.freeze_change`：true → 禁止升档，只允许降风险/回档\n
- `healthcheck.json.pause_entries` 或 `ops_state.json.pause_entries`：true → 处于止血状态，先看 reason\n

## 3) 今日升档资格（只看四项硬条件）

必须同时满足才可升档：

- 最近 N 次 `production_gate_report.json` 全部 `ok=true`（建议 N=8）\n
- `execute_plan_result.json.dry_run=false`\n
- `exec_quality_redline_report.json.ok=true` 且 `cost_deviation_redline_report.json.ok=true`\n
- `error_budget_report.json.freeze_change=false`

## 4) 盈利软门槛（按档位）

- `phase_e_profitability_soft_gate_report.json.status=PASS` 才允许升档\n
- FAIL：不升档，先降成本/降换手/优化 carry 过滤

