# 运维手册（Ops Runbook）

## 常用入口

- 启动测试网循环：`scripts/start_testnet_live.ps1`
- 测试网单次烟测（含连通性+执行门）：`python tools/testnet_live_smoke.py`
- 测试网单次烟测（从本机 secrets 注入）：`scripts/start_testnet_live_smoke_from_secrets.ps1`
- 单次执行器：`python run_executor.py`
- 一键验收：`python tools/milestone_check.py`
- 盈利迭代规则：`docs/profit_playbook.md`
- 投产盈利步骤：`docs/prod_profit_rollout.md`
- 合约官方对齐/签名 Canary：`python tools/binance_umfutures_signed_canary.py --testnet --output reports/canary/umfutures_signed_canary.json`

## 官方文档与变更源（USDⓈ-M Futures）

- USDⓈ-M Futures General Info：https://developers.binance.com/docs/derivatives/usds-margined-futures/general-info
- Derivatives Change Log（含 USDⓈ-M Futures 小节）：https://developers.binance.com/docs/derivatives/change-log
- Futures API Updates（公告示例）：https://www.binance.com/en/support/announcement/binance-futures-api-updates-2024-10-30-37f316ef883f4f739ba2cc821a3002fb
- API Updates（公告分类页）：https://www.binance.com/en-IN/support/announcement/api-updates?c=51&navId=51
- binance-futures-connector-python Releases：https://github.com/binance/binance-futures-connector-python/releases
- binance-futures-connector-python CHANGELOG：https://raw.githubusercontent.com/binance/binance-futures-connector-python/main/CHANGELOG.md

## 关键产物（真相与告警都在这里）

- 健康度：`reports/healthcheck.json`
- PnL 快照：`reports/live_pnl_snapshot.jsonl`
- PnL 日汇总：`reports/live_pnl_daily.csv`
- 对账报告：`reports/reconciliation_report.jsonl`
- 风险事件：`reports/risk_events.jsonl`
- 执行事件：`reports/executor_events.jsonl`
- OMS 状态：`reports/oms_state.json`
- 执行质量：`reports/m5_exec_quality_report.json`
- 告警汇总：`python tools/alerts_summary.py`
- 每日状态：`reports/daily_status.json`（生成：`python tools/daily_status.py` 或 `scripts/run_daily_status.ps1`）

## 暂停开仓（只平仓模式）

用于遇到行情异常、交易所异常、或你需要人工检查时的“立刻止血”。

- 暂停开仓：`python tools/ops_pause.py on`
- 恢复开仓：`python tools/ops_pause.py off`
- 一键入口：`scripts/emergency_only_reduce.ps1` / `scripts/emergency_resume_entries.ps1`

效果：
- `reports/healthcheck.json` 中 `pause_entries=true`
- 执行器进入 `risk.mode=ONLY_REDUCE`（不再发送新的 ENTRY）

注意：
- 处于暂停开仓时，默认的 M5/Milestone 验收会判定为 NO-GO（因为风险模式不是 NORMAL），这是预期的安全策略。

## 对账与风险的解释顺序

当出现 WARN/ERROR 时，按下面顺序排查：

1. `healthcheck.json`：先看 `connectivity.ok`、`time.exchange_skew_ms`、`api.*_error`（否则先解决数据获取/时间漂移）
2. `reconciliation_report.jsonl`：看 `severity` 与 `diffs[].type`
3. `risk_events.jsonl`：是否进入 ONLY_REDUCE/HALT，以及原因
4. `executor_events.jsonl`：是否有 CANCEL_SENT/STOP_SENT/HALT 等动作证据

## 计划外持仓（强一致策略）

默认策略为：如果出现计划外持仓（`POSITION_NOT_IN_PLAN`），进入 `ONLY_REDUCE`，以防止继续开新仓污染统计。

配置位置：`configs/risk_policy.json`

- `rules.position_not_in_plan_action`: `IGNORE|WARN|ONLY_REDUCE|HALT`
- `rules.position_not_in_plan_allowlist`: 允许出现的 symbol（例如用于对冲/测试的遗留仓位）

配套工具（手动清理）：`python tools/flatten_positions_not_in_plan.py --testnet`

## M6 Soak（如何让验收可 PASS）

M6 检查依赖“持续运行产生的快照与事件”。只跑一次 `run_executor.py` 不会通过 soak。

推荐流程（testnet）：
1. 启动 loop 持续运行：`python run_executor_loop.py`（默认每 15s 一次）
2. 标记 soak 起点：`python tools/m6_soak_start.py`
3. 运行一段时间后再验收：
   - smoke（约 5 分钟）：`python tools/m6_soak_check.py configs/m6_acceptance_smoke.json`
   - 本地快速自检（约 1 分钟）：`python tools/m6_soak_check.py configs/m6_acceptance_dev_quick.json`

## Gate 分层执行（高效且不降标准）

目标：日常迭代不被长跑拖慢；上线前仍能覆盖时间型风险。

通用前置：
- 任何 gate 前先执行一次：`python run_executor.py`（刷新快照，避免 M5 因 snapshot_fresh 误判）

分钟级（每次改动/每次提交）：
- 推荐：`python tools/fast_gate.py`（默认 smoke，自动跑短 loop 并验收）
- 更快：`python tools/fast_gate.py --quick`（dev_quick）
- 等价：`python tools/production_gate.py --profile smoke`

自动短跑（你不用盯）：
- 手动跑一次并落盘：`scripts/run_fast_gate.ps1 -Quick`
- 任务计划每日跑一次：`scripts/register_fast_gate_task.ps1 -Quick -StartTime 09:00`

小时级（每天一次合并/候选发布）：
- 先 `python tools/m6_soak_start.py`
- 连续运行 executor loop ≥2h（不中断）
- `python tools/production_gate.py --m6-cfg configs/m6_acceptance_2h.json`

长跑级（上线/放量）：
- 先 `python tools/m6_soak_start.py`
- 连续运行 executor loop ≥3h（默认门槛由 `configs/m6_acceptance.json` 定义）
- `python tools/production_gate.py`

## 执行门（可选但推荐，投产更确定）

当你希望把“订单终态/止损证据/达成度阈值”纳入准入门时：

- 配置阈值：`configs/m9_acceptance.json`
- 启用执行门：设置环境变量 `REQUIRE_EXECUTION_CHECK=1`
- 运行准入：`python tools/production_gate.py`

## M10-M13（可投产收敛，建议 smoke/prod profile 默认启用）

说明：这几项用于把外部不确定性、韧性演练、执行质量与交接可用性固化成硬门槛。\n
- M10 健康闸门：`python tools/m10_healthcheck_check.py --output-dir reports --require-connectivity --require-time-skew-field`\n
- M11 韧性演练（推荐输出到 drills 子目录，避免污染主 reports）：`python tools/m11_resilience_drill_runner.py --output-dir reports/drills/m11 --testnet --expect-time-skew-halt`\n
- M12 执行质量门：`python tools/m12_exec_quality_check.py --output-dir reports --cfg configs/m12_acceptance.json`\n
- M13 交接门：`python tools/m13_ops_handoff_check.py --cfg configs/m13_acceptance.json`\n
\n
profile 默认：`configs/profiles/smoke.json`、`configs/profiles/prod.json` 会自动启用 M10/M12/M13（M11 仍建议按需单独跑）。

## M6 一键长跑（推荐）

用于避免“跑到最后才发现断档/停更”的白跑：自动进度打点（20/40/60/80/100）、异常详细输出、到点自动冻结窗口并验收。

- 直接执行：`scripts/start_m6_soak_3h_autoverify.ps1`
- 2 小时候选：`scripts/start_m6_soak_2h_autoverify.ps1`
- 统一入口（推荐）：`scripts/start_m6_soak_autoverify.ps1 -Mode 2h|3h|24h`
- 日志落盘：`logs/m6_soak_YYYYMMDD_HHMMSS.log`
- 结果判定：脚本结束时会输出 `AUTO_VERIFY PASS/FAIL`

## 任务计划（Windows Scheduler，可选）

用于夜间自动跑 M6 长跑：

- 注册每日任务：`scripts/register_m6_soak_task.ps1 -StartTime 02:10`
- 示例（每天 2h）：`scripts/register_m6_soak_task.ps1 -Mode 2h -StartTime 02:10`

## 维护与守护（可选）

- 日志/事故包保留与磁盘保护：`scripts/maintenance_retention.ps1`
- loop 守护（避免意外退出导致停更）：`scripts/watchdog_executor_loop.ps1`
- 注册 loop watchdog 任务计划（开机自启）：`scripts/register_watchdog_task.ps1`
- 注册维护任务计划（每日清理/磁盘保护）：`scripts/register_maintenance_task.ps1 -StartTime 03:30`
- 注册每日状态任务计划（每日生成日报）：`scripts/register_daily_status_task.ps1 -StartTime 09:05`

## 24×7 连轴（你不手动盯）

- 开机自启全自动：`scripts/register_autorun_24x7_task.ps1 -SoakMode 2h -FastGateMinutes 10`
- 临时手动跑一轮自检：`scripts/autorun_24x7.ps1 -Once -SoakMode 2h -SoakCfg configs/m6_acceptance_dev_quick.json -FastGateMinutes 1`

## Telegram 告警（可选）

仅当你配置环境变量时启用：

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

告警会做节流（默认 5 分钟同类只发一次），避免刷屏。
