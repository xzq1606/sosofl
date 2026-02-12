# 系统全景（一页：入口 / 配置 / 产物 / 门禁 / 最小闭环）

目的：用一页回答“从哪里启动、真相在哪、谁来裁决、如何验收与回滚”，并给出 Testnet 最小闭环命令（计划→执行→门禁→一页结论）。

适用范围：Phase E（Testnet LIVE 与 Production 灰度/放量）；本地/服务器均适用（以 `OUTPUT_DIR` 为真相层）。

## 入口（启动点）

- 计划生成（Pipeline）：[run_daily_pipeline.py](file:///e:/quant-sosofl/run_daily_pipeline.py)
- 执行一次（Executor 单次编排）：[run_executor.py](file:///e:/quant-sosofl/run_executor.py)
- 常驻循环（Executor Loop，刷新 health/risk/recon/pnl）：[run_executor_loop.py](file:///e:/quant-sosofl/run_executor_loop.py)
- 统一命令入口（建议运维/交接使用）：[quantctl.py](file:///e:/quant-sosofl/tools/quantctl.py)

## 核心配置（可控输入）

- `OUTPUT_DIR`：真相层根目录（生产示例 `/var/lib/quant-sosofl/phase_e_current`；仓库 `reports/` 通常软链到它）
- Pipeline 配置：`PIPELINE_CONFIG`（默认 `configs/daily_pipeline.json`；Testnet 常用 `configs/daily_pipeline_testnet_live.json`）
- 风控策略：`RISK_POLICY_PATH`（默认 `configs/risk_policy.json`；放量档位常用 `configs/risk_policies/*`）
- Phase E 裁判策略：`configs/phase_e_pipeline_policy.json`（由 `phase_e_pipeline_controller` 读取）
- 自动结论策略：`configs/phase_e_auto_conclude_policy.json`（由 `phase_e_auto_conclude` 读取）
- Gate profile：`configs/profiles/*.json`（例如 `smoke.json`、`testnet_canary_live.json`、`rollout_300.json`）
- Secrets（只写路径与字段名）：
  - 推荐：`BINANCE_SECRETS_FILE=/etc/quant-sosofl/binance.json`（JSON 字段：`api_key`、`api_secret`）
  - 或环境变量：`BINANCE_API_KEY`、`BINANCE_API_SECRET`

## 核心产物（真相层：OUTPUT_DIR）

运行态（持续刷新，不刷新=系统失明）：
- `healthcheck.json`（字段：`ts_ms`、`pause_entries`、`connectivity.*`、`time.exchange_skew_ms`）
- `executor_events.jsonl`（事件字段：`ts_ms`、`kind`、`status`、`details`）
- `risk_events.jsonl`（字段：`ts_ms`、`new_mode`、`reason`）
- `reconciliation_report.jsonl`（字段：`ts_ms`、`severity`、`diffs[]`）
- `alerts.jsonl`（字段：`ts_ms`、`kind`、`severity`、`status`）

执行证据（执行一次/循环都会产出，门禁强依赖）：
- `execute_plan_result.json`（字段：`ts_ms`、`dry_run`、`mode`、`actions`、`order_error_count`）
- `execute_plan_result_dry_run.json`（字段：`ts_ms`、`dry_run=true`；仅演练）

计划证据（Pipeline 产出并发布）：
- `execution_plan_YYYYMMDD.csv`
- `execution_plan_latest.csv`
- `execution_plan_latest.json`（字段：`ts_ms`、`run_id`、`sha256`、`bytes`、`path`）

门禁证据（每次 gate 都要留下报告）：
- `acceptance_runs/<run_id>/production_gate_report.json`（字段：`ts_ms`、`ok`、`profile`、`failed[]`、`fatal_error`）
- `acceptance_runs/<run_id>/production_gate.log`
- `acceptance_runs/<run_id>/acceptance_events.jsonl`

裁判/结论（一页口径，面向放量与审计）：
- `decision_bundle.json`（字段：`ts_ms`、`decision`、`action`、`reasons[]`、`suggested_actions[]`、`refs{}`）
- `pipeline_report.json`（字段：`ts_ms`、`ok`、`freeze_change`、`steps[]`、`refs{}`）
- `daily_reports/phase_e_auto_conclude_latest.json|md`（字段：`ts_ms`、`status`、`action`、`reasons[]`、`evidence{}`）

## 门禁链路（谁裁决、如何止血/回滚）

- Gate（GO/NO-GO）：[production_gate.py](file:///e:/quant-sosofl/tools/production_gate.py) → 落盘 `acceptance_runs/<run_id>/production_gate_report.json`
- Phase E 裁判（汇总护栏/红线/门禁，生成裁决）：[phase_e_pipeline_controller.py](file:///e:/quant-sosofl/tools/phase_e_pipeline_controller.py) → `decision_bundle.json`
- 自动结论（只出 READY/HOLD，不做升档写盘）：[phase_e_auto_conclude.py](file:///e:/quant-sosofl/tools/phase_e_auto_conclude.py) → `daily_reports/phase_e_auto_conclude_latest.*`
- 止血控制面（唯一写入口）：`tools/ops_pause.py` → `ops_state.json`（`pause_entries`）

## 最小闭环（Testnet：计划→执行→门禁→一页结论）

下面示例按“服务器 Linux + venv”写；本地同理（把 python 路径换成你的 venv，并把 `OUTPUT_DIR` 指向本地目录）。

### 0) 统一前置（无密钥泄露）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
export BINANCE_TESTNET=1
export BINANCE_SECRETS_FILE=/etc/quant-sosofl/binance.json
export EXECUTOR_MODE=LIVE_TESTNET
export APPLY_EXECUTION_PLAN=1
export CONFIRM_EXECUTE_PLAN=1
cd /opt/quant-sosofl
PY=/opt/quant-sosofl/.venv/bin/python
```

### 1) 计划（Pipeline）

```bash
export PIPELINE_CONFIG=configs/daily_pipeline_testnet_live.json
export SKIP_EXECUTOR_ON_PIPELINE=1
$PY run_daily_pipeline.py
```

证据（必须给出路径 + 时间戳字段）：
- `"$OUTPUT_DIR/execution_plan_latest.json"` 的 `ts_ms` 与 `sha256`

```bash
$PY -c "import json; o=json.load(open('$OUTPUT_DIR/execution_plan_latest.json')); print('ts_ms=',o.get('ts_ms'),'sha256=',o.get('sha256'),'path=',o.get('path'))"
```

### 2) 执行（一次刷新 + 真实 testnet 成交）

```bash
$PY run_executor.py
```

证据：
- `"$OUTPUT_DIR/execute_plan_result.json"` 的 `ts_ms`、`dry_run=false`、`order_error_count`

```bash
$PY -c "import json; o=json.load(open('$OUTPUT_DIR/execute_plan_result.json')); print('ts_ms=',o.get('ts_ms'),'dry_run=',o.get('dry_run'),'order_error_count=',o.get('order_error_count'),'actions=',o.get('actions'))"
```

### 3) 门禁（production_gate）

```bash
$PY -m tools.production_gate --profile testnet_canary_live
```

证据：
- `"$OUTPUT_DIR/acceptance_runs/<run_id>/production_gate_report.json"` 的 `ts_ms`、`ok`、`failed[]`、`fatal_error`

```bash
rid=$($PY -c "import json; print((json.load(open('$OUTPUT_DIR/acceptance_state.json')) or {}).get('current_run_id',''))" 2>/dev/null || true)
$PY -c "import json; o=json.load(open('$OUTPUT_DIR/acceptance_runs/%s/production_gate_report.json'%('$rid'))); print('run_id=','$rid','ts_ms=',o.get('ts_ms'),'ok=',o.get('ok'),'failed=',o.get('failed'),'fatal_error=',o.get('fatal_error'))"
```

### 4) 一页结论（Phase E Auto Conclude）

```bash
$PY -m tools.phase_e_auto_conclude --output-dir "$OUTPUT_DIR" --write-latest --write-alert
```

证据：
- `"$OUTPUT_DIR/daily_reports/phase_e_auto_conclude_latest.json"` 的 `ts_ms`、`status`、`reasons[]`，并包含 gate report 的 `report_path`

```bash
$PY -c "import json; o=json.load(open('$OUTPUT_DIR/daily_reports/phase_e_auto_conclude_latest.json')); print('ts_ms=',o.get('ts_ms'),'status=',o.get('status')); print('reasons=',o.get('reasons')); print('gate_report_path=',((o.get('evidence') or {}).get('production_gate') or {}).get('latest',{}).get('report_path'))"
```

## 回滚/止血（高优先级）

高风险动作（会影响开仓）：
- 止血：`python -m tools.ops_pause on --reason "<why>"` → `pause_entries=true`
- 恢复：仅在最新 `production_gate` 为 GO 后执行 `python -m tools.ops_pause off --reason "resume_after_gate_go"`

