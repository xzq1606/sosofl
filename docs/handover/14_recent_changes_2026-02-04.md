---
title: 最近改动（2026-02-04）
---

# 最近改动（2026-02-04）

## 线上止血与恢复（Phase E Testnet）

- 处理“自动回滚后 pause_entries=true”导致系统不再开新仓的问题：以 `production_gate` 证据链为前置，再用 `ops_pause off` 解封
- 恢复执行确认链路：确保 `APPLY_EXECUTION_PLAN=1`、`CONFIRM_EXECUTE_PLAN=1`，让 `execute_plan_result.json` 持续刷新，避免 `m9_execution_check apply too old`
- 避免 STOP 路径触发交易所报错 `-4120`：建议开启 `USE_ALGO_STOP=1`

## 口径与门禁

- 执行质量红线（M16）增加 canary 配置：`configs/exec_quality_redline_policy_canary.json`，用于 testnet/低成交阶段避免被 `fill_rate` 卡死
- 执行质量红线计算支持 `min_orders_for_rate`：对低样本天做分母平滑，避免比率失真
- 每日执行质量统计按日期窗口计数（避免跨天累计放大）：`tools.directional_exec_quality_daily`

## 运维一键工具（server-side）

目标：把“看状态 / 看结论 / 判断能否解除止血 / 执行解除止血”收敛为固定入口，避免本机命令行/沙箱/引号差异影响推进，并保证每次输出都带最小证据三元组（路径 + ts_ms + gate report）。

- 新增一键脚本（建议在服务器执行）：
  - `tools/oneclick_status.py`：输出一行状态 + 证据
  - `tools/oneclick_conclude.py`：输出一行结论 + 证据三元组
  - `tools/oneclick_resume.py`：默认只判定，`--apply` 才执行 `ops_pause off`
- 文档：`docs/ops_oneclick_tools.md`
