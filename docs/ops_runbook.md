# 运维手册（Ops Runbook）

## 常用入口

- 启动测试网循环：`scripts/start_testnet_live.ps1`
- 测试网单次烟测（含连通性+执行门）：`python tools/testnet_live_smoke.py`
- 测试网单次烟测（从本机 secrets 注入）：`scripts/start_testnet_live_smoke_from_secrets.ps1`
- 单次执行器：`python run_executor.py`
- 运维一键工具（server-side，推荐）：`docs/ops_oneclick_tools.md`
- 一键验收：`python tools/milestone_check.py`
- 盈利迭代规则：`docs/profit_playbook.md`
- 投产盈利步骤：`docs/prod_profit_rollout.md`
- 东京主网盈利化落地：`docs/tokyo_mainnet_profit_playbook.md`
- 主网放量阶梯配置集：`docs/mainnet_rollout_ladder.md`
- 交接前检查清单：`docs/handover_checklist.md`
- 合约官方对齐/签名 Canary：`python tools/binance_umfutures_signed_canary.py --testnet --output reports/canary/umfutures_signed_canary.json`
- 合约官方对齐监控（变更摘要+探测，必要时自动 ONLY_REDUCE）：`python -m tools.binance_official_alignment_monitor --output-dir reports --enforce-only-reduce`

## 服务器连接（不含任何密钥）

- 服务器：`root@quant-sosofl-server`（推荐用 SSH Host alias，避免公网 IP 变动导致脚本/MCP 失效）
- 项目目录：`/opt/quant-sosofl`
- Python（服务器 venv）：`/opt/quant-sosofl/.venv/bin/python`
- 产物目录（生产固定）：`/var/lib/quant-sosofl`（通过 `OUTPUT_DIR`；仓库根目录 `reports/` 为软链，兼容旧路径）

常用自检（在本机执行）：

```bash
ssh -i C:/Users/Sosofl/.ssh/sosof.pem -o BatchMode=yes -o StrictHostKeyChecking=accept-new root@quant-sosofl-server "cd /opt/quant-sosofl && ./.venv/bin/python -m py_compile run_executor.py && echo ok"
```

MCP 运维接入说明见：`docs/mcp_setup.md`（默认 SAFE_MODE 只读 + 审计）。

Host alias 示例见：`deploy/ssh_config.example`。如果遇到 host key mismatch，可先执行：`ssh-keygen -R quant-sosofl-server`

仓库脚本已默认使用 `quant-sosofl-server` 作为远端目标；如果你把 `IdentityFile` 写进本机 ssh config，则可在脚本里用 `-KeyPath auto` 走本机配置。

## 服务器常用命令速查

### Linux（systemd）

EnvironmentFile 建议从仓库模板生成：`deploy/systemd/env.example` → `/etc/quant-sosofl/env`。

#### 首次部署边界（必须人工准备）
- SSH key：确保本机能无交互 ssh 到服务器（仅首次）。
- Secrets：把交易所密钥等敏感信息放到 `/etc/quant-sosofl/env`（或独立 secrets 文件并在 env 中引用），不得提交到仓库（仅首次或轮换时）。

#### 标准发布（单命令、可回滚）
目标：禁止临场手改生产。任何变更都通过脚本发布并自证。

```bash
cd /opt/quant-sosofl
sudo bash /opt/quant-sosofl/deploy/bootstrap/bootstrap_linux.sh
```

失败会自动回滚到 `/var/backups/quant-sosofl/<timestamp>` 的备份状态。
每次发布会生成 `/opt/quant-sosofl/build_info.json`，并同步写入 `OUTPUT_DIR/build_info.json` 用于版本追溯。

```bash
sudo systemctl status quant-sosofl-supervisor.service
sudo journalctl -u quant-sosofl-supervisor.service -n 200 --no-pager
sudo journalctl -u quant-sosofl-supervisor.service -f
systemctl list-timers --all | grep quant-sosofl
```

#### Phase E（Data/Soak/Gate 三车道）

- Data Plane：`quant-sosofl-phasee-executor-loop.service` 持续落盘健康/事件/对账/PnL
- Gate Lane：`quant-sosofl-fast-gate.timer` 周期准入（独立节拍，不被 soak 阻塞）
- Soak Lane：`tools.m6_watch` 做小时级稳定性证明与 fail-fast；失败会落事故包并触发 pause
- Strategy Refresh：`quant-sosofl-phasee-strategy-refresh.timer` 周期刷新（筛选→治理→锁参→出计划→publish；受 PumpFade gate 硬门禁保护）

证据链统一落在 `OUTPUT_DIR/acceptance_runs/<run_id>/`；m6_watch 的事故包会归档到对应 run 目录的 `incidents/` 下。

#### Phase E 每日一页结论（READY/HOLD）

目标：不用读一堆 JSON，只看一页就能回答“今天是否允许升级/放量、是否需要止血、原因是什么”。结论文件建议作为每日例会/群内留痕的唯一入口。

- 结论文件：
  - `$OUTPUT_DIR/daily_reports/phase_e_auto_conclude_latest.md`
  - `$OUTPUT_DIR/daily_reports/phase_e_auto_conclude_latest.json`
- 结论依赖的关键输入（缺失会导致 HOLD/INSUFFICIENT_DATA）：
  - `$OUTPUT_DIR/acceptance_runs/*/production_gate_report.json`（连续 GO 计数）
  - `$OUTPUT_DIR/execute_plan_result.json`（必须 dry_run=false 且足够新鲜）
  - `$OUTPUT_DIR/healthcheck.json`（必须足够新鲜且 pause_entries=false）
  - `$OUTPUT_DIR/daily_reports/daily_summary_YYYYMMDD.json`（若存在则引用 M16 摘要）
- 手动生成一次（排障时用）：
  - `/opt/quant-sosofl/.venv/bin/python -m tools.phase_e_auto_conclude --output-dir "$OUTPUT_DIR" --write-latest --write-alert`
- systemd（建议启用）：`quant-sosofl-phasee-auto-conclude.timer`（每 10 分钟刷新一次结论并写 alerts）

#### Phase E 异常分流（先止血，再定位）

按下面顺序排查，能最快把“策略问题”与“运行上下文问题”分开：

1) 产物是否在推进：看 `$OUTPUT_DIR/daily_reports/` 最新文件时间戳、`executor_events.jsonl` 是否持续追加  
2) 是否被止血：看 `ops_pause.json`（若存在）与 `healthcheck.json` 的 `pause_entries`  
3) 门禁是否 NO-GO：看最新 `acceptance_runs/<run_id>/production_gate_report.json` 的 `failed`  
4) 是否执行确认缺失：看 `$OUTPUT_DIR/execute_plan_result.json` 是否存在、是否 dry_run=false、是否过期  
5) 再看 systemd 与锁：`systemctl status ...`、`/var/lib/quant-sosofl/phase_e_locks/*`  

#### 现场诊断快照（结构化 JSON）
用于回答“线上到底跑哪版、锁是否生效、服务状态与告警是什么”。

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.ops_snapshot --env-file /etc/quant-sosofl/env --repo-dir /opt/quant-sosofl --pretty
```

#### 交接自检（建议交接前跑一遍）

目标：把“产物是否齐全、日报是否包含归因/成本偏差、基础门禁是否可过”一次性输出成 JSON。

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.handover_check --pretty
```

需要顺手验证 smoke 门禁时：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.handover_check --run-production-gate-smoke --pretty
```

```bash
cd /opt/quant-sosofl
tail -n 50 reports/alerts.jsonl
cat reports/daily_status_simple.md
python tools/alerts_summary.py
python tools/production_gate.py --profile smoke
python tools/production_gate.py --profile smoke --wait-sec 420 --poll-sec 15
```

```bash
cd /opt/quant-sosofl
python tools/ops_pause.py on
python tools/ops_pause.py off
```

### Windows（任务计划/脚本）

```powershell
Get-Process python -ErrorAction SilentlyContinue | Select-Object Id,ProcessName,StartTime,CPU,Path
Get-ScheduledTask | ? { $_.TaskName -match 'quant|sosofl|autorun|watchdog|soak' } | Select-Object TaskName,State
Get-ChildItem -Path reports -File | Sort-Object LastWriteTime -Descending | Select-Object -First 20 Name,LastWriteTime,Length
```

```powershell
python tools/production_gate.py --profile smoke
python tools/ops_pause.py on
python tools/ops_pause.py off
python tools/alerts_summary.py
```

## 官方对齐 / 投产前必查（USDⓈ-M Futures）

### 基础文档（含 Testnet Base URL）

- General Info：https://developers.binance.com/docs/derivatives/usds-margined-futures/general-info
- Futures API Docs（镜像汇总页）：https://binance-docs.github.io/apidocs/futures/en/
- Base URL（prod）：https://fapi.binance.com
- Base URL（testnet）：https://demo-fapi.binance.com

### Change Log（发布前必查）

- Derivatives Change Log：https://developers.binance.com/docs/derivatives/change-log（注意筛选 “USDⓈ-M Futures” 小节）

### SDK 版本变更（破坏性变更/新增端点）

- binance-futures-connector-python Releases：https://github.com/binance/binance-futures-connector-python/releases
- binance-futures-connector-python CHANGELOG：https://raw.githubusercontent.com/binance/binance-futures-connector-python/main/CHANGELOG.md

### 公告订阅（重大变更预警）

- API Updates（公告分类页）：https://www.binance.com/en-IN/support/announcement/api-updates?c=51&navId=51
- Futures API Updates（公告示例页，便于订阅/排查）：https://www.binance.com/en/support/announcement/binance-futures-api-updates-2024-10-30-37f316ef883f4f739ba2cc821a3002fb

### 官方对齐监控（无人值守）

- 目的：当 USDM 官方文档/Changelog/SDK 发生变更时，自动触发“降风险”（暂停开仓），避免无人值守时因 breaking change 失去止损/减仓能力。
- 产物：
  - `official_alignment_report.json`：本次抓取摘要（hash/last_modified/etag）
  - `binance_official_alignment_state.json`：对齐状态（acked 基线）
- systemd（生产）：`quant-sosofl-phasee-official-alignment.timer`（每 6h 运行）
- 手动运行（本地/生产通用）：
  - 执行：`python -m tools.binance_official_alignment_monitor --output-dir reports --enforce-only-reduce`
  - ack（确认变更已评估/已适配后更新基线）：`python -m tools.binance_official_alignment_monitor --output-dir reports --ack`
  - ack 并自动恢复开仓（仅对齐监控触发的暂停）：`python -m tools.binance_official_alignment_monitor --output-dir reports --ack --resume-on-ack`
- 关键环境变量：
  - `OFFICIAL_ALIGN_ENFORCE_ONLY_REDUCE=1`：发生变化时自动暂停开仓（生产 timer 已默认启用）
  - `OFFICIAL_ALIGN_ENFORCE_KEYS=...`：强制对齐的 key 白名单（默认只包含稳定且与 USDM 执行强相关的输入源）
  - `OFFICIAL_ALIGN_RESUME_ON_ACK=1`：ack 时自动尝试 `ops_pause off`（仅对齐监控触发的暂停）

## 关键产物（真相与告警都在这里）

- 健康度：`healthcheck.json`
- PnL 快照：`live_pnl_snapshot.jsonl`
- PnL 日汇总：`live_pnl_daily.csv`
- 对账报告：`reconciliation_report.jsonl`
- 风险事件：`risk_events.jsonl`
- 执行事件：`executor_events.jsonl`
- OMS 状态：`oms_state.json`
- 执行质量：`m5_exec_quality_report.json`
- Income 明细：`income_events.jsonl` + `income_cursor.json`
- 日归因：`daily_attribution.json`
- 成本偏差：`cost_assumptions.json` + `cost_deviation_report.json`
- 版本追溯：`build_info.json`
- 告警汇总：`python tools/alerts_summary.py`
- 每日状态：`daily_status.json`（生成：`python tools/daily_status.py` 或 `scripts/run_daily_status.ps1`）

说明：以上文件在开发默认位于仓库根目录 `reports/`；生产固定写入 `OUTPUT_DIR=/var/lib/quant-sosofl`，并将 `reports/` 软链到 `OUTPUT_DIR`，因此你仍可以按 `reports/<file>` 路径查看同一份内容。

## 归因与成本偏差（交接必读）

目标：把“净收益”拆到可解释维度，并对齐费用/滑点偏差，供 M14/放量决策引用。

- `daily_attribution.json`
  - `totals.net_income/funding/fees/realized_pnl`：按收益类型汇总
  - `by_symbol[*].net_income`：按 symbol 汇总（用于找收益集中与异常）
  - `coverage.abs_income_symbol_ratio`：归因覆盖率（越接近 1 越完整）
- `cost_deviation_report.json`
  - `observed.fee_bps`：基于当日 fees 与名义成交额换算的费用 bps
  - `deviation.fee_bps`：相对预期（`EXPECTED_TAKER_FEE_BPS`）的偏差
  - `deviation.adverse_slippage_bps_mean`：相对预期滑点均值的偏差（基于 `m5_exec_quality_report.json`）
- `daily_status.json`
  - `attribution`：归因摘要（便于日报展示）
  - `cost_deviation_report`：成本偏差报告文件路径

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
- supervisor 会周期性运行 fast_gate；当 fast_gate 通过后，会自动尝试 `ops_pause off`（无需手动干预）。

## 对账与风险的解释顺序

当出现 WARN/ERROR 时，按下面顺序排查：

1. `healthcheck.json`：先看 `connectivity.ok`、`time.exchange_skew_ms`、`api.*_error`（否则先解决数据获取/时间漂移）
2. `reconciliation_report.jsonl`：看 `severity` 与 `diffs[].type`
3. `risk_events.jsonl`：是否进入 ONLY_REDUCE/HALT，以及原因
4. `executor_events.jsonl`：是否有 CANCEL_SENT/STOP_SENT/HALT 等动作证据

## 计划外持仓（强一致策略）

默认策略为：如果出现计划外持仓（`POSITION_NOT_IN_PLAN`），进入 `ONLY_REDUCE`，以防止继续开新仓污染统计。

配置位置：默认 `configs/risk_policy.json`；可通过环境变量 `RISK_POLICY_PATH` 覆盖（用于灰度档位/放量分档）。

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

规范化发布链入口（推荐统一使用）：
- 分钟级（每次改动）：`scripts/run_release_pipeline.ps1 -Stage quick -Profile smoke`
- 小时级 smoke（候选发布前自检）：`scripts/run_release_pipeline.ps1 -Stage smoke -Profile smoke`
- 2h/3h/24h 长跑（上线/放量前）：`scripts/run_release_pipeline.ps1 -Stage 2h|3h|24h -Profile prod|prod_strict`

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

## M14 盈利门（可选扩展：归因覆盖率/成本偏差）

默认 M14 只看 `live_pnl_daily.csv` 的窗口累计净收益与回撤；如需把“归因完整性/费用偏差/滑点偏差”纳入 NO-GO，可在 `configs/m14_acceptance.json` 配置：

- `min_attribution_abs_income_symbol_ratio`：最低归因覆盖率（例如 `0.85`）
- `max_fee_bps_deviation`：费用偏差绝对值上限（例如 `2.0`）
- `max_slippage_bps_mean_deviation`：滑点均值偏差绝对值上限（例如 `3.0`）

门禁依赖文件：`daily_attribution.json`、`cost_deviation_report.json`（由 `daily_status` 自动生成）。

## 演练开关（避免误把系统锁在 ONLY_REDUCE）

以下环境变量用于演练/故障注入；如果你发现系统长期处于 `pause_entries=true` 或 `risk_mode=ONLY_REDUCE`，优先检查它们是否被遗留开启：

- `BINANCE_CONNECTIVITY_FORCE_FAIL=1`：连通性探测强制失败
- `BINANCE_FORCE_OPEN_ORDERS_FAIL=1`：open orders 私有探测强制失败
- `BINANCE_FORCE_POSITIONS_FAIL=1`：positions 私有探测强制失败
- `BINANCE_CONNECTIVITY_FORCE_SERVER_TIME_SKEW_MS=<ms>`：人为制造时间漂移
- `GATE_IGNORE_OPS_PAUSE=1`：仅用于 gate 演练，忽略 pause_entries（谨慎）

推荐用一次快照检查把“环境变量/锁/日志体量/systemd 状态”放在同一屏里看：

- `python -m tools.ops_snapshot --pretty`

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

## 规范化生产链（推荐）

- SOP：`docs/production_chain_sop.md`
- 交易所变更监控：`docs/binance_change_watch.md`
- 一键注册任务计划（两种模式二选一）：`scripts/register_release_pipeline_tasks.ps1`

## 告警推送（可选）

默认关闭。仅当你显式配置环境变量时启用（建议只推送大事）：

- `ALERT_NOTIFY_ENABLED=1`
- `ALERT_NOTIFY_MIN_SEVERITY=CRITICAL`（默认就是 CRITICAL）
- `ALERT_NOTIFY_CHANNEL=telegram|webhook|serverchan`（默认 telegram）

告警会做节流（默认 5 分钟同类只发一次），避免刷屏。

实现方式：

- 告警器脚本：`tools/telegram_notifier.py`（读取 `reports/alerts.jsonl` + `reports/risk_events.jsonl`）
- 已接入：`tools/supervisor.py` 与 `tools/m6_watch.py` 会在关键阶段写 alerts 后触发一次 notifier

### Telegram（可选）

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

### Webhook（推荐用于国内自建/企业IM）

- `ALERT_WEBHOOK_URL=<你的webhook地址>`
- `ALERT_WEBHOOK_PROVIDER=wecom|feishu|dingtalk|generic`（默认 generic）
- `ALERT_WEBHOOK_SECRET=<可选>`（仅在飞书/钉钉开启签名校验时需要）

### 微信（Server酱，推荐：最少操作）

你只需要做一次操作：

1. 打开 Server酱，微信扫码登录
2. 拿到 SendKey
3. 在服务器环境变量里配置：

- `ALERT_NOTIFY_ENABLED=1`
- `ALERT_NOTIFY_MIN_SEVERITY=CRITICAL`（默认 CRITICAL，只推送大事）
- `ALERT_NOTIFY_CHANNEL=serverchan`
- `ALERT_SERVERCHAN_SENDKEY=<你的SendKey>`

可选参数：

- `--dry-run`：不发送，只打印将要发送的内容
- `--throttle-sec`：覆盖默认节流秒数（默认 300）
