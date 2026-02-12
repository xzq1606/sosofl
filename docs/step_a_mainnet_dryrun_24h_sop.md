# Step A：主网 Dry-Run 24h SOP（防白跑版）

目标：用 24 小时把“主网运维闭环”跑成稳定默认；严格不下单、不消耗资金。

## 0. 安全前置（必须）

- `EXECUTOR_MODE=dry_run`
- `ALLOW_MAINNET_LIVE=0`
- `APPLY_EXECUTION_PLAN=0`
- `CONFIRM_EXECUTE_PLAN=0`
- `OUTPUT_DIR` 与 `LOCK_DIR` 必须一致

模板参考：`deploy/env.mainnet.example`

## 1. 5 分钟落地校验（不通过就不要跑 24h）

### 1.1 一键 preflight（推荐）

在服务器执行：

`python -m tools.step_a_preflight --output-dir /opt/quant-sosofl/reports_mainnet --pipeline-config configs/daily_pipeline_mainnet_rollout_0_dryrun.json --max-age-sec 600`

判定：
- 输出 `overall=GO`：可以进入 24h
- 输出 `overall=NO-GO`：先修复（继续跑只会白跑）

### 1.2 systemd 运行态核对（只读）

- executor loop：`quant-sosofl-mainnet-executor-loop.service` 必须 active(running)
- daily pipeline：`quant-sosofl-mainnet-daily-pipeline.timer` 必须 active(waiting)
- daily status：`quant-sosofl-mainnet-daily-status.timer` 必须 active(waiting)

关键：在 `/etc/quant-sosofl/env.mainnet` 里配置 `PIPELINE_CONFIG=configs/daily_pipeline_mainnet_rollout_0_dryrun.json`。

## 2. 24h 期间怎么监控（只看证据链）

在 `OUTPUT_DIR=/opt/quant-sosofl/reports_mainnet`，必须持续推进：

- `healthcheck.json`
- `live_pnl_snapshot.jsonl`
- `executor_events.jsonl`
- `risk_events.jsonl`
- `reconciliation_report.jsonl`

建议每天至少跑 1 次：

- `python tools/production_gate.py --profile rollout_dryrun`
- `python -m tools.daily_status --output-dir /opt/quant-sosofl/reports_mainnet`

## 3. 24h 验收标准（Step A PASS）

- 产物不断档：快照与事件流持续推进（断档不超过可接受阈值，例如 180s）
- 对账稳定：`reconciliation_report.jsonl` 的 `severity` 长期为 `OK`
- 风险模式稳定：不应反复进入 `HALT`
- 告警稳定：近 2h 的 FAIL/ERROR 接近 0（以 `daily_status.json` 汇总为准）

## 4. 红线与止血（任何时刻触发都先进入安全态）

红线（任一满足就止血）：
- recon severity != OK
- `pause_entries=true` 持续存在
- 关键产物断档持续扩大
- time skew/connectivity 明显异常

止血动作：
- 暂停开仓：`python tools/ops_pause.py on`
- 恢复开仓：`python tools/ops_pause.py off`

## 5. 常见白跑原因（按优先级排查）

1) systemd 仍在跑旧 unit（PIPELINE_CONFIG 没切到 dryrun）\n
2) OUTPUT_DIR/LOCK_DIR 不一致导致锁漂移\n
3) 目录权限或磁盘空间不足导致产物写不出\n
4) 网络/时间漂移导致健康检查失败并触发降级\n
