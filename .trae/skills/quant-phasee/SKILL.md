---
name: "quant-phasee"
description: "Phase E 放量/升档/监控与证据链（systemd gate/execute_plan/dry_run/pause_entries）。当用户要评估是否升档、解释 GO/NO-GO 或排查放量异常时调用。"
---

# Quant Phase E（放量与升档）

## 何时调用

- 需要判断“是否可以从 300 升到 800/更高”并给出可审计证据链
- systemd 监控在跑，但 gate 出现 NO-GO / dry_run=true / pause_entries=true 等异常
- 需要固化“连续 N 次 GO”与“执行确认”作为升档门禁

## 你需要提供

- 远端 OUTPUT_DIR（默认 `/var/lib/quant-sosofl/phase_e_current`）
- 当前目标档位与 profile（例如 `rollout_300` / `rollout_800`）
- 最近一次异常时间窗口（若有）

## 推荐排查/验收顺序（助手应遵循）

1) 先看“监控是否在产生产物”
- `acceptance_runs/<run_id>/production_gate_report.json` 是否持续新增
- systemd timer/service 是否在按周期触发

2) 再看“门禁是否正确拦截”
- 关注 `failed` 中是否有 `m9_stop_coverage_check`
- 若失败原因包含 `m9_dry_run_true`，优先核对 `execute_plan_result.json` 的 `dry_run`

3) 再看“执行是否被止血/暂停”
- `healthcheck.json` 的 `pause_entries`
- ops_pause/only-reduce 是否被触发

4) 最后看“执行确认与冷却窗口”
- `execute_plan_result.json`：`dry_run=false` 是否满足
- `APPLY_PLAN_MIN_INTERVAL_SEC` 是否导致未 apply

## 常见坑（助手应主动检查）

- 任何其它流程如果对同一个 `OUTPUT_DIR` 调用 `tools.execute_plan --dry-run`，可能覆盖 `execute_plan_result.json`，导致 m9 误判为 dry-run。
- 若发现此类情况：应把 dry-run 的结果写到隔离目录（如 daily_reports），或使用 `--plan` 指向明确的 plan 文件。

## 输出格式

- 结论：继续监控 / 升档 / 暂缓升档
- 证据链：最近 4 次 gate 的 run_id + ok/profile/failed，及 execute_plan_result 的 dry_run/pause_entries
- 最小动作：需要执行的命令（例如强制 apply、重启 timer、回滚到 300）

### A：极简 + 建议

必须保持固定结构：

- 结论：一行
- 证据三元组：一行（conclude/ts_ms/gate_report）
- 深度建议：1-3 条（关键判断/风险边界/下一步）

## 参考

- Phase E 放量手册：`docs/phase_e_rollout_runbook.md`
- Gate 报告目录：`$OUTPUT_DIR/acceptance_runs/`
