# Phase E 做空系统：隐患→证据→动作对照表（Profit-First）

目标：把“做空无人值守”里最容易击穿盈利的隐患，固化成可审计的证据链（产物）与标准动作（门禁/降级/回滚）。

| 隐患 | 典型症状 | 证据产物（OUTPUT_DIR） | 判定口径 | 自动/建议动作 | 回滚/止血 |
|---|---|---|---|---|---|
| 数据延迟/缺 bar | 信号漂移、候选池异常变小 | `data_quality_report.json`、`strategy_screening_report.json` | `data_quality_report.status!=PASS` | `HOLD_UPGRADE`（observe）；必要时 `ENFORCE_ONLY_REDUCE`（enforce） | `ops_pause on`，待数据恢复后再解除 |
| JSONL 体量膨胀 | status_snapshot / gate 变慢或 OOM | `jsonl_budget_report.json`、`alerts.jsonl(kind=log_rotated)` | 超过 warn/fail 阈值 | `HOLD_UPGRADE`，并触发轮转 | 暂停升级；必要时重启 executor-loop |
| 对账异常 | 资产/仓位不一致 | `reconciliation_report.jsonl`、`decision_bundle.signals.reconciliation` | severity!=OK 或 diffs>0 | `FIX_RECONCILIATION` / `DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO` | `ops_pause on`，修复后再恢复 |
| 依赖类抖动（API/时间偏差） | ONLY_REDUCE 突然触发 | `healthcheck.json`、`risk_events.jsonl`、`ops_state.json` | `ops_pause_reason in {api_failed,time_skew,connectivity_failed}` | 允许 auto_clear 后恢复；不升级 | 等 auto_clear 证据出现；否则人工止血 |
| 做空挤仓/跳空 | 单标的瞬间大幅反向 | `squeeze_risk_report.json` | risky_symbols/阈值触发 | `HOLD_UPGRADE` / `REDUCE_POSITION_SIZE` | 降仓或暂停开仓，观察窗口后再放量 |
| Funding 翻转/尾部 | funding 由正转负且波动大 | `funding_risk_report.json`、`live_pnl_snapshot.jsonl` | p10/neg_frac/flip_count | `HOLD_UPGRADE` / `REDUCE_POSITION_SIZE` | 降仓、降低杠杆；必要时回滚档位 |
| 流动性恶化（滑点） | 净收益被滑点吞噬 | `liquidity_gate_report.json`、`m5_exec_quality_report.json`、`cost_deviation_report.json` | slippage p90 超阈 | `HOLD_UPGRADE` / `REDUCE_POSITION_SIZE` | 降换手/降名义/回滚档位 |
| 止损链路破坏 | -4120 / 缺 stop | `executor_events.jsonl`、`production_gate` failed（m9/m6） | stop coverage fail | `ENFORCE_ONLY_REDUCE` | `ops_pause on`，修复后再恢复 |
| 风险预算不一致 | 升级永远 HOLD 或放量后超限 | `risk_budget_report.json`、`decision_bundle.cfg_evidence` | limits 与仓位结构不匹配 | `HOLD_UPGRADE`，提示切换 risk_policy | 回滚到上一档预算/配置 |
| 配置漂移 | report 指向旧 cfg 路径 | `decision_bundle.cfg_evidence`、`pipeline_report.manifest.cfg_files` | cfg sha 不一致/缺失 | 阻止升级，要求以 sha 追溯 | 固化配置快照，重跑 pipeline |

建议将本表作为值守与复盘的“统一语言”：每次异常只需要报 3 行：结论 + 证据三元组 + 对照表行号/动作。

