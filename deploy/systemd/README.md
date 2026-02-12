# systemd（主网）部署文件约定

目标：保持仓库部署文件干净、无歧义，避免因为“旧文件/多文件”造成误用。

## 1. 主网常驻服务

- Executor Loop（24x7）：`quant-sosofl-mainnet-executor-loop.service`

## 1.5 Phase E（长跑验证）常驻服务与定时任务

- Executor Loop（24x7）：`quant-sosofl-phasee-executor-loop.service`
- Fast Gate（每 10 分钟，独立车道）：`quant-sosofl-fast-gate.service` + `.timer`
- Daily Gate（每 6 小时）：`quant-sosofl-phasee-daily-gate.service` + `.timer`
- Production Gate（每 5 分钟）：`quant-sosofl-phasee-production-gate.service` + `.timer`
- Production Gate Evidence（每 5 分钟）：`quant-sosofl-phasee-production-gate-evidence.service` + `.timer`
- Daily Attribution（每日）：`quant-sosofl-phasee-daily-attribution.service` + `.timer`
- Cost Deviation Report（每日）：`quant-sosofl-phasee-cost-deviation-report.service` + `.timer`
- Auto Conclude（每 10 分钟）：`quant-sosofl-phasee-auto-conclude.service` + `.timer`

## 2. 主网定时任务

- Daily Pipeline（出执行计划）：`quant-sosofl-mainnet-daily-pipeline.service` + `.timer`
- Daily Status（出日报）：`quant-sosofl-mainnet-daily-status.service` + `.timer`

## 3. 关键配置来源（统一入口）

所有运行参数以 `/etc/quant-sosofl/env.mainnet` 为准，其中 Step A（dry_run）必须包含：

- `EXECUTOR_MODE=dry_run`
- `ALLOW_MAINNET_LIVE=0`
- `APPLY_EXECUTION_PLAN=0`
- `CONFIRM_EXECUTE_PLAN=0`
- `OUTPUT_DIR` 与 `LOCK_DIR` 必须一致
- `PIPELINE_CONFIG=configs/daily_pipeline_mainnet_rollout_0_dryrun.json`

模板参考：`deploy/env.mainnet.example`

Phase E 参数以 `/etc/quant-sosofl/env.phase_e` 为准，模板参考：`deploy/env.phase_e.example`
