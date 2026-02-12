# Directional Short Dry-Run 指引（50 scale）

## 目标
- 主策略：Directional short_only（perp-only）吃下跌 β
- 保护：趋势过滤 + reduceOnly STOP（默认 5%）+ 门禁（β、交易次数、回撤、ONLY_REDUCE 占比）

## Phase A：趋势过滤 2x2 扫描

```powershell
python tools/directional_trend_filter_scan.py `
  --symbols BTC/USDT,ETH/USDT `
  --days 90 `
  --interval 1h `
  --execution-mode dynamic `
  --ma-sets "168,600,2376;240,720,2880" `
  --confirm-bars "1,3"
```

产物：`reports/experiments/directional_trend_filter_scan_90d_1h/summary_*.csv` 与 `best_*.json`

## Phase B：β 扫描与 whitelist

```powershell
python tools/directional_beta_scan.py `
  --symbols BTC/USDT,ETH/USDT `
  --days 90 `
  --interval 1h `
  --execution-mode dynamic `
  --trend-filter-enabled `
  --trend-ma-fast 168 `
  --trend-ma-mid 600 `
  --trend-ma-slow 2376 `
  --trend-confirm-bars 1 `
  --min-beta 0.8
```

产物：`reports/experiments/directional_beta_scan_90d_1h/beta_scan_*.csv` 与 `symbols_whitelist_*.csv`

## Phase C：止损误伤率分析（5% vs 7%）

```powershell
python tools/directional_stop_analysis.py `
  --symbols BTC/USDT,ETH/USDT `
  --days 90 `
  --interval 1h `
  --execution-mode dynamic `
  --trend-filter-enabled `
  --trend-ma-fast 168 `
  --trend-ma-mid 600 `
  --trend-ma-slow 2376 `
  --trend-confirm-bars 1 `
  --stop-bps-a 500 `
  --stop-bps-b 700
```

产物：`reports/experiments/directional_stop_analysis_90d_1h/stop_*bps_*.csv` 与 `summary_*.json`

## Phase D：门禁阈值自校准（p25/p75×1.2）

```powershell
python tools/directional_acceptance_calibrate.py `
  --scan-csv reports/experiments/directional_beta_scan_90d_1h/beta_scan_<ts>.csv `
  --symbols BTC/USDT,ETH/USDT
```

将输出的 recommended 值写入：`configs/m15_directional_acceptance.json`

## Phase E：50 scale dry-run（7 天）

### 1) 生成 execution_plan（BTC/ETH）

```powershell
python tools/generate_directional_short_plan.py `
  --output-dir reports `
  --symbols BTC/USDT,ETH/USDT `
  --max-positions 2 `
  --total-capital-budget 10000 `
  --leverage 1 `
  --executor-mode dry_run
```

1) 设置输出目录与 profile：

```powershell
$env:OUTPUT_DIR = "reports"
$env:ACCEPTANCE_PROFILE = "directional_short_scale50"
```

2) 使用 production_gate 做一次验收（只读产物，不下单）：

```powershell
python tools/production_gate.py --profile directional_short_scale50
```

3) 周期性生成最新 β 扫描产物（例如每天一次），以便 m15 读取最近 3 次结果：

```powershell
python tools/directional_beta_scan.py --symbols BTC/USDT,ETH/USDT --days 90 --interval 1h --execution-mode dynamic --min-beta 0.0
```

## 证据链（每个 run 必须留存）

| 产物 | 典型路径 | 用途 |
|------|----------|------|
| execution_plan | `$OUTPUT_DIR/execution_plan_YYYYMMDD.csv` | 执行目标输入（executor/execute_plan 读取） |
| β 扫描 | `reports/experiments/directional_beta_scan_90d_1h/beta_scan_*.csv` | m15 读取最近 N 次 β |
| whitelist | `reports/experiments/directional_beta_scan_90d_1h/symbols_whitelist_*.csv` | Phase B 输出，作为选币依据 |
| risk_events | `$OUTPUT_DIR/risk_events.jsonl` | 统计 ONLY_REDUCE 占比（Phase E 才启用） |
| m15 报告 | `$OUTPUT_DIR/m15_directional_beta_report.json` | GO/NO-GO 证据（含阈值与原因） |
| 执行器事件 | `$OUTPUT_DIR/executor_events.jsonl` | 复盘止损单/下单错误/模式切换 |
| cost / exec quality | `$OUTPUT_DIR/*cost*`、`$OUTPUT_DIR/*exec*` | 监控成本偏差与执行质量（由既有门禁产出） |

## 常见失真点（务必规避）

1) **OUTPUT_DIR 污染**
   - 现象：m15 因 `risk_events.jsonl` 的历史 ONLY_REDUCE 记录而误判 FAIL
   - 规避：每次 dry-run 用独立 `$OUTPUT_DIR`（推荐带时间戳的子目录）

2) **PowerShell 参数分隔**
   - `--ma-sets` 含 `;` 必须加引号，否则会被当成命令分隔符

3) **only_reduce_ratio_cap 的阶段使用**
   - `configs/m15_directional_acceptance.json` 默认 `only_reduce_ratio_cap=null`
   - Phase E 才建议手动设为 `0.3`，并确保 `$OUTPUT_DIR` 为本次 run 的独立目录

## Phase E 工具化运行（推荐）

目录结构规范（每次 7 天 dry-run 用独立 run 目录）：

```
reports/
  runs/
    directional_50_YYYYMMDD_HHMMSS/
      execution_plan_*.csv
      risk_events.jsonl
      executor_events.jsonl
      daily_beta_scans/
      daily_reports/
      phase_e_summary.json
```

初始化（创建 run_dir + 生成 plan）：

```powershell
python tools/directional_phase_e_init.py --output-root reports --tag directional_50 --profile directional_short_scale50_phase_e
```

每日执行（gate + β 扫描落盘 + exec quality 日统计）：

```powershell
python tools/directional_daily_gate.py --run-dir <run_dir>
```

7 天汇总：

```powershell
python tools/directional_phase_e_summary.py --run-dir <run_dir> --summary-dir reports/summary
```

production_gate 前置检查（避免每天翻日志找“缺产物/快照不足”）：

```powershell
python tools/directional_phase_e_precheck.py --run-dir <run_dir>
```

## 降级与升档（建议口径）

降级路径（风险优先、可回溯）：

| 状态 | 触发条件（建议） | 恢复条件（建议） |
|------|------------------|------------------|
| NORMAL → ONLY_REDUCE | β 连续 3 次 < 0.7 或 daily_loss 超阈值 | β 连续 2 次 > 0.8 |
| ONLY_REDUCE → HALT | ONLY_REDUCE 持续 > 48h 或累计亏损 > 8% | 人工审阅 + 门禁 PASS |

升档节奏（最小停留 + 升档条件）：

| 档位 | 最小停留 | 升档条件（建议） |
|------|----------|------------------|
| 50 | 7 天 | 门禁 GO ≥ 5 天 + β ≥ 0.7 + 无 HALT |
| 100 | 7 天 | 门禁 GO ≥ 5 天 + 执行质量达标 |
| 300 | 14 天 | PnL 可归因 + 成本偏差 ≤ 10% |
| 800 | 14 天 | 无连续亏损 > 3 天 |

## 熊市做空 KPI（核心原则：熊市做空盈利）

这套策略的北极星指标是：**在熊市窗口里做空能否赚钱、能否稳定吃到下跌 β**。因此 KPI 必须以“熊市”定义为前提，并且只在熊市窗口上做评价。

### 熊市定义（可调）

默认把窗口判为熊市的条件是：
- `spot_return <= -5%`（可调）

### KPI 指标（建议）

| 指标 | 口径 | 解释 |
|------|------|------|
| bear_mean_filtered_strategy_return | 熊市窗口内的策略净收益（%）均值 | 必须为正，体现“熊市做空盈利” |
| bear_mean_filtered_beta | 熊市窗口内 `strategy_return / abs(short_baseline_return)` | 接近 1 表示吃到大部分下跌 |
| bear_mean_filtered_drawdown_abs | 熊市窗口内最大回撤绝对值均值 | 控制亏损路径，避免爆仓式波动 |
| bear_mean_filtered_trade_count | 熊市窗口内交易次数均值 | 用于识别“靠频繁摩擦换收益”的模式漂移 |

### 一键生成熊市 KPI 报表（离线验证）

```powershell
python tools/directional_bear_kpi.py `
  --symbols BTC/USDT,ETH/USDT `
  --days 90 `
  --interval 1h `
  --execution-mode dynamic `
  --trend-filter-enabled `
  --trend-ma-fast 168 `
  --trend-ma-mid 600 `
  --trend-ma-slow 2376 `
  --trend-confirm-bars 1
```

### KPI 变更验收（beta 下降容忍度）

任何改动（趋势过滤/止损/门禁/新功能）在合并前必须跑熊市 KPI，并满足对应的 beta 下降容忍度：

| 变更类型 | bear_beta 下降容忍度（建议） |
|----------|-----------------------------|
| 趋势过滤参数调整 | ≤ 5% |
| 止损阈值调整 | ≤ 3% |
| 门禁规则变更 | ≤ 2% |
| 新功能引入 | ≤ 10% |

### 放量门槛（示例）

| 档位 | 最小停留 | bear_return 门槛 | bear_beta 门槛 |
|------|----------|------------------|----------------|
| 50 | 7 天 | > 0 | ≥ 0.70 |
| 100 | 7 天 | > 2% | ≥ 0.75 |
| 300 | 14 天 | > 5% | ≥ 0.80 |
| 800 | 14 天 | > 8% | ≥ 0.85 |
