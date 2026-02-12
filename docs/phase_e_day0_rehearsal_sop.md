## Day0 预演 SOP（30 分钟内消除结构性失败）

目标：在 30 分钟内验证 Phase E 7 天游程不会因“缺产物/顺序不对/门禁组合不匹配”结构性失败。

### 0. 前置条件（必须满足）

- 使用 Phase E profile：`directional_short_scale50_phase_e`
- 本次 run 使用独立目录：`reports/runs/directional_50_YYYYMMDD_HHMMSS/`

### 1. Step 1：初始化 run_dir（约 2 分钟）

```powershell
python tools/directional_phase_e_init.py --output-root reports --tag directional_50 --profile directional_short_scale50_phase_e
```

检查点：
- run_dir 已创建
- run_dir 下存在 `execution_plan_*.csv`
- run_dir 下存在 `phase_e_config.json`

### 2. Step 2：启动 executor_loop（后台运行）

```powershell
$RUN_DIR = "<替换为上一步输出的 run_dir>"
$env:OUTPUT_DIR = $RUN_DIR
$env:ACCEPTANCE_PROFILE = "directional_short_scale50_phase_e"
$env:LOOP_SECONDS = "1"
$env:MAX_LOOPS = "800"
Start-Process -NoNewWindow python -ArgumentList "run_executor_loop.py"
```

说明：
- 预演阶段为了快速累积 `live_pnl_snapshot.jsonl`，把 `LOOP_SECONDS` 临时调到 1 秒。
- 真实 7 天游程请不要使用 MAX_LOOPS；让 loop 长期运行即可。

### 3. Step 3：等待产物积累（约 10–15 分钟）

```powershell
Start-Sleep -Seconds 600
```

检查点（至少满足）：
- `healthcheck.json` 存在并持续更新
- `oms_state.json` 存在
- `live_pnl_snapshot.jsonl` 至少 3 条，并且覆盖 ≥ 5 分钟

### 4. Step 4：执行 precheck（必须 PASS）

```powershell
python tools/directional_phase_e_precheck.py --run-dir $RUN_DIR --healthcheck-max-age-sec 300 --min-pnl-snapshots 3 --min-pnl-coverage-sec 300 --max-pnl-gap-sec 180
```

通过标准：
- `ok=true`

常见 FAIL 与处理：
- `healthcheck_age_ok=false`：executor_loop 未运行或已停止，重启 loop
- `live_pnl_snapshot_coverage_ok=false`：运行时间不足，继续等待
- `live_pnl_snapshot_gap_ok=false`：loop 间隔过大或运行不稳定，检查 loop 是否卡死

### 5. Step 5：执行 daily_gate（验证产物顺序）

```powershell
python tools/directional_daily_gate.py --run-dir $RUN_DIR --profile directional_short_scale50_phase_e --min-beta 0.0
```

daily_gate 内部固定顺序：
1) beta_scan → 生成 `experiments/directional_beta_scan_90d_1h/beta_scan_*.csv`（M15 依赖）
2) apply_plan → 生成 `oms_state.execution_plan_apply` 与 `execute_plan_result.json`（M9/M12 依赖）
3) m5_exec_quality_report → 生成 `m5_exec_quality_report.json`（M12 依赖）
4) production_gate → 汇总判定

通过标准（消除结构性失败即可）：
- M6 不再出现 `insufficient snapshots` / `covered_ms` / `max_gap`
- M9 不再出现 `missing execution_plan_apply`
- M10 不再出现 `missing healthcheck.json`
- M12 不再出现 `missing m5_exec_quality_report.json`
- M15 不再出现 `missing/insufficient beta_scan_*.csv`

### 6. 预演成功判定

只要满足：
- precheck 为 PASS
- daily_gate 不再出现以上“结构性缺产物”失败

即可进入 Phase E 7 天游程长跑。

