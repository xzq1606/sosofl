# 命令安全矩阵（给模型用）

目的：让模型在执行/建议命令前，能明确“是否有副作用、写到哪里、需要什么前置条件、失败怎么止血”，避免把排障/验收变成误操作。

定义（副作用等级）：

- L0：只读（不写盘）
- L1：只写 `OUTPUT_DIR` 产物（可回放、可清理）
- L2：写控制面状态（例如 `ops_state.json`），会影响执行行为
- L3：写系统配置/运行拓扑（例如 `/etc/quant-sosofl/env.phase_e`、systemd override），属于高风险动作

## 1) 默认规则（模型必须遵守）

- 未确认环境（服务器/本地、testnet/live、OUTPUT_DIR）之前，只允许 L0/L1
- 任何 L2/L3 动作必须在建议中写明：为什么要做、会写哪些文件、如何回滚/恢复
- 遇到“证据不足但可能有经济风险”：优先建议 L2 止血（`ops pause on`），再继续收集证据

## 2) 常用命令矩阵（统一入口）

| 命令 | 等级 | 写入/影响 | 前置条件 | 产物/证据 | 失败处置 |
|---|---:|---|---|---|---|
| `quantctl qa run` | L1 | 写测试输出到临时目录 | 无 | qa_check 输出 | 回滚无（仅诊断） |
| `quantctl ops snapshot --pretty` | L1 | 写入/输出快照；Linux 下读取 systemd | 服务器可访问 systemd（Linux） | stdout JSON（含 timers/locks/产物新鲜度） | 回滚无（仅诊断） |
| `quantctl phasee judge status-snapshot` | L1 | 写 `status_snapshot.json` | `OUTPUT_DIR` 可读写 | `status_snapshot.json` | 回滚无（可删除该产物） |
| `quantctl phasee judge continuity --write-alert` | L2 | 可能追加 `alerts.jsonl` | `OUTPUT_DIR` 可写 | `phase_e_continuity_report.json` + 可选告警 | 如误报：不影响资金，清理 alerts 或提高阈值 |
| `quantctl phasee gate production --profile ...` | L1 | 写 `acceptance_runs/*` | 产物存在且新鲜 | `production_gate_report.json` | 失败=NO-GO（不要自动修复，先止血/排障） |
| `quantctl release verify --write-report ...` | L1 | 写核验报告 | `sha256sum.txt` 可读 | `release_verify_report.json` | 不一致=事故，立即停止继续放量动作 |
| `quantctl ops pause on/off` | L2 | 写 `ops_state.json` 影响开仓 | 控制面锁可用 | `ops_state.json` + `healthcheck.json` | 恢复：`pause off`（必须写 reason） |
| `quantctl phasee rollout profile-consistency` | L1 | 写 `rollout_profile_consistency_report.json` | repo 可读 | 报告 JSON | NO-GO：停止升档，修 profile/risk_policy |
| `quantctl phasee rollout apply-env-profile --execute` | L3 | 写 `/etc/quant-sosofl/env.phase_e` | 仅服务器；控制面锁/双钥匙（如启用） | env 备份 `.bak_*` + stdout verify | 立即回滚：恢复备份文件并重载服务 |
| `quantctl phasee rollout upgrade --execute` | L3 | 可能触发升档写盘（资金风险） | 必须满足 gate + 连续 GO + readiness | `phase_e_auto_upgrade_state.json` + alerts | 失败/异常：止血、保持档位不升，按 runbook 复盘 |
| `quantctl server acceptance ...` | L1/L2 | 聚合验收；可选写 alerts | 服务器 /opt/quant-sosofl | `server_acceptance_report.json` | NO-GO：按协议止血并修复一致性 |

## 3) 高风险动作的“必写说明模板”

当建议 L2/L3 命令时，必须按以下字段组织输出：

- 动作：要执行的命令
- 写入点：会写哪些文件（例如 `ops_state.json`、`/etc/quant-sosofl/env.phase_e`）
- 目的：解决什么风险
- 回滚：如何恢复到之前状态
- 验证：执行后看哪些 `OUTPUT_DIR` 产物字段/时间戳确认生效

