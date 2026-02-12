# Phase E strategy-refresh 验收清单（可复制）

目标：保证 “PumpFade gate → candidates → whitelist → govern → screening → lock → publish” 全链路正确，且不会因陈旧/错配证据误发布。

## 0) 前置：环境与目录

- OUTPUT_DIR：`/var/lib/quant-sosofl/phase_e_current`
- 工作目录：`/opt/quant-sosofl`

## 1) 一键验收（推荐）

```bash
sudo systemctl start quant-sosofl-phasee-strategy-refresh.service
sudo systemctl status quant-sosofl-phasee-strategy-refresh.service --no-pager -l | tail -n 120
```

通过标准：
- service 为成功（exit=0 或 exit=2）
- 若 exit=2：必须在 `strategy_refresh_report.json` 看到 `failed_step` 与 `reasons`

## 2) 关键门禁（必须）

### 2.1 PumpFade gate 必须 GO 且新鲜

检查：
- `pump_fade_gate_report.json.ok==true`
- `pump_fade_gate_report.json.tier>=GO`
- `now_ms - pump_fade_gate_report.json.ts_ms <= 6h`（默认，可由参数调整）

证据：
- `pump_fade_gate_report.json`
- `strategy_refresh_report.json`（若 fail）

### 2.2 candidates 同源一致

检查：
- `pump_fade_gate_report.json.inputs.candidates_csv` 与本次 refresh 使用的 candidates 路径一致

证据：
- `pump_fade_gate_report.json.inputs.candidates_csv`
- `strategy_refresh_report.json.reasons` 中不得出现 `pump_fade_gate_candidates_csv_mismatch`

## 3) 策略刷新闭环（必须）

### 3.1 whitelist 同源（AUTO）

检查：
- 存在 `pump_fade_gate_eligible_whitelist.csv`
- 文件内 symbol 数量 > 0

证据：
- `pump_fade_gate_eligible_whitelist.csv`

### 3.2 universe governance 有产出

检查：
- `universe_governance_report.json.ok==true`
- `universe_governance_report.json.selected>=1`
- 存在 `universe_governance_whitelist.csv`

证据：
- `universe_governance_report.json`
- `universe_governance_whitelist.csv`

### 3.3 screening 有产出

检查：
- 存在 `strategy_screening_report.json`
- 允许 `global_top` 为空，但必须至少有 `per_symbol` 输出（锁参可回退）

证据：
- `strategy_screening_report.json`

### 3.4 lock 与 publish 有产出

检查：
- 存在 `plan_gen/locked_cfgs/*_locked_YYYYMMDD.json`
- 存在 `execution_plan_latest.txt` 且指向当日 `execution_plan_YYYYMMDD.csv`

证据：
- `plan_gen/locked_cfgs/*`
- `execution_plan_latest.txt`
- `plan_publish_report.json`（如存在）

## 4) 手工复现（debug 用）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.phase_e_strategy_refresh \
  --output-dir "$OUTPUT_DIR" \
  --whitelist-csv AUTO \
  --screening-cfg configs/strategy_screening_policy_phase_e.json \
  --base-alpha-cfg configs/directional_short_perp_plan_gen.json \
  --plan-publish-alpha-cfg configs/directional_short_perp_plan_gen.json \
  --max-positions 10 \
  --publish
```

