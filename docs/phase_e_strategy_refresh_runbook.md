# Phase E 策略刷新（strategy-refresh）Runbook

目标：把 “筛选 → 治理 → 锁参 → 出计划 → publish” 收敛为可复现、可审计、可门禁的稳定闭环。

## 核心约束（避免误发布）

- 必须存在并通过 PumpFade 门禁：`pump_fade_gate_report.json` 且 `tier>=GO`
- 必须新鲜：默认要求 `pump_fade_gate_report.json.ts_ms` 距当前 `<= 6h`
- 必须一致：`pump_fade_gate_report.json.inputs.candidates_csv` 必须与本次 refresh 使用的 candidates 路径一致
- whitelist 必须同源：默认 `--whitelist-csv AUTO`，从 `pump_fade_canary.csv` 导出 `pump_fade_gate_eligible_whitelist.csv`

以上任何一条不满足：会写 `strategy_refresh_report.json` 并以 `exit=2` 结束（systemd 视为成功退出），不会 publish。

## systemd 入口（推荐）

- 单次执行：
  - `sudo systemctl start quant-sosofl-phasee-strategy-refresh.service`
- 定时执行：
  - `sudo systemctl enable --now quant-sosofl-phasee-strategy-refresh.timer`

说明：`quant-sosofl-phasee-strategy-refresh.service` 已配置 `Wants/After=quant-sosofl-phasee-pipeline-controller.service`，用于保证证据链先于 refresh。

验收清单：`phase_e_strategy_refresh_acceptance_checklist.md`

## 手工复现（服务器）

假设 `OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current`：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.phase_e_strategy_refresh \
  --output-dir /var/lib/quant-sosofl/phase_e_current \
  --whitelist-csv AUTO \
  --screening-cfg configs/strategy_screening_policy_phase_e.json \
  --base-alpha-cfg configs/directional_short_perp_plan_gen.json \
  --plan-publish-alpha-cfg configs/directional_short_perp_plan_gen.json \
  --max-positions 10 \
  --publish
```

## 证据链产物（OUTPUT_DIR）

必须存在（或由本次运行生成）：
- `pump_fade_gate_report.json`（来源：pipeline-controller 的 pump_fade gate）
- `pump_fade_canary.csv`（候选池）
- `pump_fade_gate_eligible_whitelist.csv`（由 refresh 从 canary 导出）
- `universe_governance_report.json` / `universe_governance_whitelist.csv`（governed whitelist）
- `strategy_screening_report.json`（筛选结果）
- `plan_gen/locked_cfgs/*_locked_YYYYMMDD.json`（锁参输出）
- `plan_gen/stage/<...>/execution_plan_YYYYMMDD.csv`（stage 计划）
- `execution_plan_latest.txt` + `execution_plan_YYYYMMDD.csv`（publish 后）
- `strategy_refresh_report.json` / `strategy_refresh_events.jsonl`（refresh 总结与事件）

## 失败诊断（只看一眼）

- `failed_step=pump_fade_gate`：
  - `missing_pump_fade_gate_report`：pipeline-controller 未产出/未跑
  - `pump_fade_gate_stale ...`：产物过期（默认 6h）
  - `pump_fade_gate_candidates_csv_mismatch`：gate 证据与本次 candidates 不同源
  - `pump_fade_gate_not_ok ...`：tier 不满足（默认 >=GO）
- `failed_step=universe_governance_report`：治理没选出 symbol（见 `universe_governance_report.json.selected`）
- `failed_step=strategy_screening_report`：筛选失败（检查 screening cfg 与 governed universe 尺寸是否匹配）
- `failed_step=lock_directional_short_perp_params`：锁参失败（查看 `strategy_screening_report.json` 的 global/per_symbol）
- `failed_step=phase_e_plan_publish`：出计划或 publish 失败（查看 plan_publish 产物与执行侧约束）
