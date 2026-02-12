# ADR 0001: OUTPUT_DIR 契约与 systemd 纳管

## 背景

项目存在长期运行与可审计产物（health/risk/recon/PnL/执行事件等）。如果产物路径不固定、运行不被纳管、日志不轮转，会导致：

- 证据链分散，门禁与排障失真
- 事件文件无限增长（存储与性能风险）
- 版本与配置难以追溯

## 决策

- 统一使用固定产物目录：`/var/lib/quant-sosofl`（通过 `OUTPUT_DIR`）\n
- 启用严格模式：`OUTPUT_DIR_STRICT=1`\n
- 将仓库目录下的 `reports/` 软链到 `OUTPUT_DIR`，使“默认路径与固定路径”一致
- 使用 systemd units/timers 对 supervisor、daily status 等运维任务进行纳管，并限制服务仅能写入 `OUTPUT_DIR`

## 影响

- 所有产物（`executor_events.jsonl`、`live_pnl_snapshot.jsonl`、`daily_status.json` 等）集中在同一目录\n
- 可通过 systemd hardening 将写路径收敛到 `ReadWritePaths=/var/lib/quant-sosofl`\n
- 便于启用 logrotate 以及紧急轮转工具，避免单文件无限增长

