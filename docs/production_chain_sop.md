# 生产链 SOP（规范化落地）

## 目标

以 `reports/` 为唯一事实源，以验收门为唯一裁判，把系统从“能跑”规范为“可持续运行、可审计、可放量”。

## 核心原则

1. 产物链优先：任何时候 `live_pnl_snapshot/reconciliation/risk/healthcheck` 断档都视为生产故障。
2. 分层门禁：分钟级发现退化、小时级发现运行问题、24h 发现时间型风险。
3. 先止血后修复：遇到异常先 ONLY_REDUCE，再恢复。
4. 统一入口：团队只使用 `scripts/run_release_pipeline.ps1` 作为门禁入口。

## 发布列车（唯一入口）

- 分钟级（每次改动）：`scripts/run_release_pipeline.ps1 -Stage quick -Profile smoke`
- 候选发布 smoke：`scripts/run_release_pipeline.ps1 -Stage smoke -Profile smoke`
- 上线/放量前长跑：`scripts/run_release_pipeline.ps1 -Stage 2h|3h|24h -Profile prod|prod_strict`
 - 需要生成可交付发布包（zip + 指纹清单）：在上述命令后追加 `-Bundle`（产物会落到对应 `acceptance_runs/<run_id>/release_bundle/`）
 - 需要新开一条验收 run（避免复用当前 run）：追加 `-ForceNewRun`

说明：
- `smoke`：默认纳入 M10/M12/M13，并用短 M6 配置。
- `prod`：面向投产的默认门槛。
- `prod_strict`：在 prod 基础上额外要求 M9（执行证据）。

## 24×7 运行模式（两选一）

### 模式 A：Supervisor（推荐）

用途：一条任务即可完成 fast_gate 周期跑 + soak 长跑 + 失败退避；适合常态 24×7。

- 注册开机自启：`scripts/register_autorun_24x7_task.ps1 -SoakMode 2h -FastGateMinutes 10 -Profile smoke`

注意：该任务会禁用 loop watchdog，避免重复守护。

### 模式 B：Watchdog + 周期任务（可控、易拆分）

用途：把守护、门禁、长跑、日报拆成独立任务；适合你希望分别调整节奏/窗口的场景。

- 开机自启守护 loop：`scripts/register_watchdog_task.ps1 -LoopSeconds 15 -CheckIntervalSec 30 -SnapshotStaleSec 180 -MaxRestartsPerHour 6`
- 周期 fast_gate：`scripts/register_fast_gate_periodic_task.ps1 -IntervalMinutes 10 -Quick -Profile smoke`
- 每日 2h/3h soak：`scripts/register_m6_soak_task.ps1 -Mode 2h -StartTime 02:10 -Profile smoke`
- 每日状态：`scripts/register_daily_status_task.ps1 -StartTime 09:05`
- 每日维护：`scripts/register_maintenance_task.ps1 -StartTime 03:30`
- 自动止血/自检：`scripts/register_auto_remediate_task.ps1 -IntervalMinutes 30 -Profile smoke`
- 生产链保活（防 supervisor 意外退出）：`scripts/register_keepalive_task.ps1 -IntervalMinutes 5`

## 日常排障顺序（只看 reports）

1. `reports/healthcheck.json`：连通性/时间漂移/暂停开仓
2. `reports/reconciliation_report.jsonl`：severity 与 diffs
3. `reports/risk_events.jsonl`：是否 ONLY_REDUCE/HALT，以及原因
4. `reports/executor_events.jsonl`：是否有 ORDER_ERROR/PLAN_EXECUTOR_* 等证据
5. `reports/incidents/*`：失败时的自动事故包

## 止血与恢复

- 立即止血：`python tools/ops_pause.py on`
- 恢复开仓：`python tools/ops_pause.py off`

## M9（执行证据）刷新（用于严格门禁）

当 M9 因 `execution_plan_apply` 过旧失败时，可用：

- `scripts/refresh_m9_apply_dry_run.ps1`
