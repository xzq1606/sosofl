# 测试网真实成交闭环验收清单（Phase E）

目标：把“dry-run 假健康”变成“真实可复盘的成交与风险证据”，并用 `OUTPUT_DIR` 产物完成 GO/NO-GO。

## 0. 事实源与入口

- 事实源：`OUTPUT_DIR`（默认生产：`/var/lib/quant-sosofl/phase_e_current`）
- 验收证据链：`$OUTPUT_DIR/acceptance_runs/*/production_gate_report.json`（建议以它作为“是否可升档/是否可无人值守”的单一事实源）
- 执行入口：`run_executor_loop.py` → `run_executor.py`
- 快照入口：`python -m tools.phase_e_status_snapshot --write-file`
- 门禁入口：`python -m tools.production_gate --profile <profile>`

## T1：真实成交闭环（必须先过）

### T1.1 前置开关（不满足就永远 0 单）

- `ops_state.json.pause_entries=false`（运维止血开关）
  - 入口：`python -m tools.ops_pause off`
  - 证据：`$OUTPUT_DIR/ops_state.json`
- `healthcheck.json.pause_entries=false`（健康态整体许可）
  - 证据：`$OUTPUT_DIR/healthcheck.json`
- `CONFIRM_EXECUTE_PLAN=1` 或 `CONFIRM_LIVE=1`（真实下单确认开关）
  - 依据：执行循环在 `confirmed=false` 时会强制 `tools.execute_plan --dry-run`（见 [run_executor.py](file:///e:/quant-sosofl/run_executor.py#L955-L986)）
  - 证据：`$OUTPUT_DIR/executor_events.jsonl` 中 `PLAN_EXECUTOR_RUN.cmd` 不包含 `--dry-run`

### T1.2 验收证据（全部来自 OUTPUT_DIR）

- 下单/执行证据
  - `executor_events.jsonl`：出现 `PLAN_EXECUTOR_RUN` 且 cmd 不含 `--dry-run`
  - `executor_events.jsonl`：出现 `ORDER*`/`EXEC*` 相关事件（具体 kind 以运行态为准）
  - `status_snapshot.json.execution.orders_count > 0`
- 仓位/敞口证据
  - `live_pnl_snapshot.jsonl`：`account.positions_count > 0` 或 `total_notional > 0`
- 对账证据
  - `reconciliation_report.jsonl`：最新一条 `severity=OK`
- 风控证据
  - `risk_events.jsonl`：窗口内 `new_mode` 长时间保持 `NORMAL`
  - 若出现 `ONLY_REDUCE/HALT`：必须能从 `risk_events.jsonl.reason` 解释触发源

## T2：24h 稳定性（在真实成交条件下）

目标：证明不是“能开一单”，而是能长跑且可无人值守。
建议分两段验收：先 2h（快速发现配置/无人值守断链），再 24h（逼出偶发问题）。

### T2.1 运行窗口

- 先跑至少 2h，再跑至少 24h（或按你们的 `m6_acceptance_24h.json` 口径）

### T2.2 验收证据

- 连续门禁 GO（关键）
  - 最近窗口内 `acceptance_runs` 产出的 `production_gate_report.json` 均为 `ok=true` 且 `failed=[]`
  - 若你们的 gate timer 为 5min：2h 约等于 24 次连续 GO；24h 约等于 288 次连续 GO
- 产物持续新鲜（时间戳推进）
  - `healthcheck.json.ts_ms`、`oms_state.json.ts_ms`、`status_snapshot.json.ts_ms` 持续推进
- 对账稳定
  - `reconciliation_report.jsonl` 最近窗口内无 `severity!=OK`
- 执行质量不过红线
  - `m5_exec_quality_report.json` 存在且 `ok=true`
  - 若启用红线：`exec_quality_redline_report.json` 为 `ok=true`
- 风控稳定
  - `risk_events.jsonl`：窗口内 `ONLY_REDUCE/HALT` 次数低且可解释（例如演练 FORCED、人工止血）
- Canary 口径说明（测试网阶段允许的最小“差异化配置”）
  - 可以使用 `rollout_300_canary` 作为验收 profile（用于把“真成交+无人值守”优先跑通）
  - 若临时关闭了 `m17_cost_deviation_redline_check`：需要在成本偏差报表有足够天数后再恢复开启
  - 建议用两档 profile 分层推进：先 `rollout_300_canary`（成本红线可暂时关闭），再切 `rollout_300_canary_strict_cost`（恢复 `require_m17=true`）

## T3：无人值守就绪（主网前置）

### T3.1 告警能出门

- notifier timer 处于 active（systemd）
- 触发一条测试告警能送达（email/telegram/webhook 任一通道）
- 证据：`alerts.jsonl` 有 notifier 处理留痕（若你们已落盘）

### T3.2 自愈在线（避免 pause 锁死无人解）

- `quant-sosofl-auto-remediate.timer` 处于 active（systemd）
- 自愈触发 pause/unpause 会写入 `alerts.jsonl`（见 [auto_remediate.py](file:///e:/quant-sosofl/tools/auto_remediate.py#L208-L248)）
- 门禁需要看到“心跳文件”新鲜
  - `auto_remediate_state.json.ts_ms` 与 `telegram_notifier_state.json.ts_ms` 必须在 `max_age_sec` 窗口内（优先从 `PHASEE_STATE_DIR`/`/var/lib/quant-sosofl/phase_e_state` 读取，兼容 OUTPUT_DIR 下旧位置）

## 常见 NO-GO 与最快定位路径

- 0 单但 gate GO：优先检查 `pause_entries` 与 `confirmed` 两个硬开关
  - `ops_state.json.pause_entries` / `healthcheck.json.pause_entries`
  - `executor_events.jsonl` 的 `PLAN_EXECUTOR_RUN.cmd` 是否含 `--dry-run`
- 频繁 ONLY_REDUCE：看 `risk_events.jsonl` 最后一条 `reason`
  - `ops_pause`：人为/自愈止血
  - `connectivity_failed:*` / `api_fetch_failed:*` / `time_skew`：健康链路触发
