# Phase E 控制面副作用清单

本文把“会改变线上状态/写盘/重启服务”的工具脚本做成可审计清单，目的是让任何一次操作都能回答：

- 它会读什么（输入证据来自哪里）
- 它会写什么（写到 OUTPUT_DIR 还是系统目录）
- 它会重启什么（systemd 影响范围）
- 它是否受控制面互斥（PHASEE_CONTROL_PLANE）约束
- 它的证据产物在哪里（如何复盘、如何回滚）

## 总原则（你应该默认遵守）

- 唯一真根：所有运行产物必须在 `OUTPUT_DIR` 下（见 [operational_contracts.md](operational_contracts.md)）。
- 控制面互斥：凡是“写系统文件/重启服务/改变开仓状态”的动作，建议开启 `PHASEE_CONTROL_PLANE_ENFORCE=1` 并使用双钥匙解锁（见 [phase_e_control_plane_mutex.md](phase_e_control_plane_mutex.md)）。
- 审计留痕：任何控制面动作应至少写入 `OUTPUT_DIR/alerts.jsonl` 或 `OUTPUT_DIR/*_state.json`（便于追责与复盘）。

## 关键目录与文件（副作用落点）

- `OUTPUT_DIR/`：运行产物根目录（healthcheck、events、reports、decision_bundle、gate reports 等）
- `OUTPUT_DIR/ops_state.json`：开仓止血开关（`pause_entries`）
- `/etc/quant-sosofl/env.phase_e`：Phase E 运行环境变量（会影响 executor loop 的行为）
- `/etc/systemd/system/quant-sosofl-phasee-production-gate.service.d/override.conf`：production gate profile 覆盖（会影响门禁所用 profile）

## 控制面互斥（PHASEE_CONTROL_PLANE）机制

控制面互斥由 [phase_e_control_plane.py](../tools/phase_e_control_plane.py) 提供：

- `PHASEE_CONTROL_PLANE_ENFORCE=1`：强制互斥
- `PHASEE_CONTROL_PLANE_UNLOCK=1` 且 `PHASEE_CONTROL_PLANE_TOKEN == PHASEE_CONTROL_PLANE_TOKEN_CONFIRM`：双钥匙解锁
- lock 文件/互斥体：Linux 为 `LOCK_DIR/phasee_control_plane.lock`，Windows 为全局 mutex

## 副作用清单（按脚本）

### 1) 手动止血/解止血：tools/ops_pause.py

- 读：
  - `OUTPUT_DIR`（环境变量）
  - `PHASEE_CONTROL_PLANE_*`（如开启 enforce）
- 写：
  - `OUTPUT_DIR/ops_state.json`（`pause_entries/ts_ms/reason/last_reason`）
- 重启：无
- 互斥：若开启 enforce，必须拿到 control plane lock 且完成双钥匙
- 证据：
  - `ops_state.json` 本身就是证据

### 2) 切换 profile/env overlay：tools/phase_e_apply_env_profile.py

- 读：
  - `configs/profiles/<profile>.json` 的 `env` 段
  - `OUTPUT_DIR/decision_bundle.json`（默认要求 GO，防止在 NO_GO 时改运行态）
  - `PHASEE_CONTROL_PLANE_*`（如开启 enforce）
- 写：
  - `/etc/quant-sosofl/env.phase_e`（会自动生成 `.bak_<ts>` 备份）
- 重启：无（只改 env 文件；服务是否重启取决于外部流程）
- 互斥：若开启 enforce，必须拿到 control plane lock 且完成双钥匙
- 证据：
  - 工具 stdout JSON（包含 changed_keys、decision_bundle_gate 结果）
  - env 文件的 `.bak_<ts>` 备份

### 3) 自动升档（修改风控档位并重启服务）：tools/phase_e_auto_upgrade.py

- 触发开关：
  - 必须显式设置 `PHASEE_ALLOW_AUTO_UPGRADE=1`，否则只写入 INFO alert 不执行
- 读：
  - `OUTPUT_DIR/decision_bundle.json`（含 `decision/action/suggested_actions`，用于阻断升级）
  - `OUTPUT_DIR/healthcheck.json`、`OUTPUT_DIR/ops_state.json`、`OUTPUT_DIR/risk_events.jsonl`（阻断 paused/only-reduce）
  - `configs/phase_e_rollout_ladder.json`（升档阶梯）与 `configs/risk_policies/*`
  - `/etc/systemd/.../override.conf`（读取当前 production gate profile）
  - `PHASEE_CONTROL_PLANE_*`（如开启 enforce）
- 写：
  - `/etc/quant-sosofl/env.phase_e`：写入 `RISK_POLICY_PATH` 与 `MAX_TOTAL_NOTIONAL`（写前备份 `.bak_<ts>`）
  - `/etc/systemd/system/quant-sosofl-phasee-production-gate.service.d/override.conf`：写 `PHASEE_PRODUCTION_GATE_PROFILE=<next_profile>`（写前备份 `.bak_<ts>`）
  - `OUTPUT_DIR/phase_e_auto_upgrade_state.json`（state/history）
  - `OUTPUT_DIR/alerts.jsonl`（kind=phase_e_auto_upgrade）
- 重启：
  - `systemctl daemon-reload`
  - `systemctl restart quant-sosofl-phasee-executor-loop.service`
  - `systemctl restart quant-sosofl-phasee-production-gate.timer`
- 互斥：若开启 enforce，必须拿到 control plane lock 且完成双钥匙
- 证据：
  - `phase_e_auto_upgrade_state.json`
  - `alerts.jsonl` 中对应事件
  - env/override 的 `.bak_<ts>` 备份用于回滚

### 4) 自动回滚（止血 + 降级执行参数 + 重启执行器）：tools/phase_e_auto_rollback.py

- 触发开关：
  - 必须显式设置 `PHASEE_AUTO_ROLLBACK_ENABLED=1`，否则不执行
- 读：
  - `OUTPUT_DIR/alerts.jsonl`（近窗 critical 统计）
  - `OUTPUT_DIR/risk_events.jsonl`（近窗/24h ONLY_REDUCE 统计）
  - `OUTPUT_DIR/live_pnl_snapshot.jsonl`（`total_unrealized_pnl/today_income.net_income`）
  - `OUTPUT_DIR/decision_bundle.json`、`OUTPUT_DIR/m14_profitability_report.json`（可选）
  - 当前 `RISK_POLICY_PATH`（读取 policy limits 作为触发阈值）
  - `/etc/quant-sosofl/env.phase_e`（读取当前 `CONFIRM_EXECUTE_PLAN/APPLY_EXECUTION_PLAN/...`）
  - `PHASEE_CONTROL_PLANE_*`（如开启 enforce）
- 写：
  - `OUTPUT_DIR/ops_state.json`：强制 `pause_entries=true reason=auto_rollback`
  - `/etc/quant-sosofl/env.phase_e`：将 `CONFIRM_EXECUTE_PLAN=0`、`APPLY_EXECUTION_PLAN=0`，并按环境变量可选写入 `RISK_POLICY_PATH/MAX_TOTAL_NOTIONAL/EXECUTOR_MODE`
  - `OUTPUT_DIR/alerts.jsonl`（kind=phase_e_auto_rollback）
- 重启：
  - `systemctl restart quant-sosofl-phasee-executor-loop.service`（默认 service 可配置）
- 互斥：若开启 enforce，必须拿到 control plane lock 且完成双钥匙
- 证据：
  - `ops_state.json`
  - `alerts.jsonl` 中 rollback_applied 记录（包含 reasons/actions）

### 5) 计划发布（写入 active execution_plan）：tools/phase_e_plan_publish.py

- 读：
  - `configs/whitelists/universe_active.csv` 或传入 `--symbols`
  - `configs/directional_short_perp_plan_gen.json`（或 locked cfg）
  - `RISK_POLICY_PATH` / `MAX_TOTAL_NOTIONAL`（限制 max_positions 与资金预算）
  - `OUTPUT_DIR/error_budget_report.json`（freeze_change=true 时会回退到 baseline）
  - `PHASEE_CONTROL_PLANE_*`（仅 publish 时会尝试互斥）
- 写（始终写）：
  - `OUTPUT_DIR/plan_gen/stage/<date>_<ts>_<strategy>/...`
  - `OUTPUT_DIR/plan_publish_report.json`
  - `OUTPUT_DIR/plan_publish_events.jsonl`
- 写（仅 `--publish` 时写）：
  - `OUTPUT_DIR/plan_gen/published/<strategy>/execution_plan_<date>.csv`
  - `OUTPUT_DIR/execution_plan_<date>.csv`（active）
  - `OUTPUT_DIR/execution_plan_latest.txt`
- 重启：无
- 互斥：仅 publish 时；若开启 enforce，必须拿到 control plane lock 且完成双钥匙
- 证据：
  - `plan_publish_report.json`（包含策略选择原因、输入 cfg、stage_dir、published 路径）

### 6) 策略刷新（串联 universe_governance + screening + plan_publish）：tools/phase_e_strategy_refresh.py

- 读：
  - `OUTPUT_DIR/pump_fade_gate_report.json`（默认要求通过且不 stale）
  - `configs/universe_governance_policy.json`、`configs/strategy_screening_policy.json`
  - `configs/directional_short_perp_plan_gen.json`（并会先生成 locked cfg）
- 写：
  - `OUTPUT_DIR/universe_governance_report.json` + whitelist（由子模块写）
  - `OUTPUT_DIR/strategy_screening_report.json`（由子模块写）
  - `OUTPUT_DIR/plan_gen/locked_cfgs/*_locked_*.json`
  - `OUTPUT_DIR/strategy_refresh_report.json`
  - `OUTPUT_DIR/strategy_refresh_events.jsonl`
  - 以及下游 `phase_e_plan_publish.py` 的产物（若启用 publish，会写 active execution_plan）
- 重启：无
- 互斥：自身不直接互斥；publish 的互斥由 `phase_e_plan_publish.py` 执行
- 证据：
  - `strategy_refresh_report.json`（steps 列表包含每个子步骤 exit_code）

### 7) 自动自愈（会触发 ops_pause 与 smoke gate）：tools/auto_remediate.py

- 读：
  - `OUTPUT_DIR/healthcheck.json`
  - `OUTPUT_DIR/live_pnl_snapshot.jsonl`
  - `OUTPUT_DIR/reconciliation_report.jsonl`
  - `OUTPUT_DIR/risk_events.jsonl`
  - `OUTPUT_DIR/alerts.jsonl`
- 写：
  - `STATE_DIR/auto_remediate_state.json` 与 `OUTPUT_DIR/auto_remediate_state.json`
  - `OUTPUT_DIR/alerts.jsonl`（kind=auto_remediate/auto_remediate_unpause/auto_remediate_skip）
- 触发的外部动作：
  - 可能调用 `tools.ops_pause on/off`（通过子进程）
  - 可能调用 `tools.preflight_gate --m6-cfg ... --profile <AUTO_REMEDIATE_PROFILE>`（smoke gate）
- 重启：无
- 互斥：自身不直接互斥；调用 `ops_pause` 时若 enforce 会受控制面互斥约束
- 证据：
  - `auto_remediate_state.json`
  - `alerts.jsonl`

### 8) 产物契约检查（可能发 CRITICAL alert）：tools/artifact_contracts_check.py

- 读：
  - `configs/phase_e_artifact_contracts.json`（契约列表与 max_age_sec/required_fields）
  - `OUTPUT_DIR/<contract.path>`（逐个文件检查存在性/字段/新鲜度）
- 写：
  - `OUTPUT_DIR/artifact_contracts_report.json`
  - `OUTPUT_DIR/artifact_contracts_state.json`（用于告警节流）
  - `OUTPUT_DIR/alerts.jsonl`（kind=artifact_contracts severity=CRITICAL，当存在缺失/过期/坏 JSON）
- 重启：无
- 互斥：无
- 证据：
  - `artifact_contracts_report.json`（failed 列表）

## 审计与回滚建议（最小闭环）

- 审计：先看 `OUTPUT_DIR/alerts.jsonl`，再看对应 `*_report.json`/`*_state.json`，最后对照 `/etc/quant-sosofl/env.phase_e(.bak_*)` 与 systemd override 备份。
- 回滚：
  - env 类：用 `.bak_<ts>` 恢复 `/etc/quant-sosofl/env.phase_e`，然后重启相关服务
  - override 类：用 `.bak_<ts>` 恢复 override.conf，`systemctl daemon-reload` 后重启 gate timer
