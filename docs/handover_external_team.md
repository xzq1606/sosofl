# 量化系统交接文档（对外团队）
 
版本：2026-01-13  
仓库根目录：`E:\quant-sosofl` 
 
## 1. 当前结论与状态
 
### 1.1 生产（选币/回测）口径
- 默认采用“合理保守”的稳健口径：成本压力 + walk-forward(3 段) + stable whitelist(≥8)。
- 关键配置：
  - 生产 pipeline 配置：[daily_pipeline_prod_live.json](file:///e:/quant-sosofl/configs/daily_pipeline_prod_live.json)
  - M5 验收门槛：[m5_acceptance.json](file:///e:/quant-sosofl/configs/m5_acceptance.json)

里程碑编号口径：见 [milestone_definitions.md](file:///e:/quant-sosofl/docs/milestone_definitions.md)。
 
### 1.2 Testnet Soak（M6）当前运行态
- Executor loop：正在运行（15s 间隔）。
- 风控状态：`risk.mode=NORMAL`、`recon.severity=OK`（来自 `reports/healthcheck.json`）。
- Soak 起点：`reports/m6_soak_start.json` 记录 ts_ms=1768296652287。
 
相关产物：
- 健康状态：`reports/healthcheck.json`
- 资金/持仓快照：`reports/live_pnl_snapshot.jsonl`
- 对账报告：`reports/reconciliation_report.jsonl`
- 执行事件：`reports/executor_events.jsonl`
- 执行汇总：`reports/executor_summary.csv`
 
## 2. 系统模块与职责边界
 
### 2.1 Pipeline（选币/生成执行计划）
- 入口：`run_daily_pipeline.py`
- 核心产物（每日）：
  - `reports/execution_plan_YYYYMMDD.csv`：执行计划（executor 的输入）
  - `reports/runs/<run_id>/...`：每次 pipeline 的 run 目录（rank、whitelist、instructions 等）
 
### 2.2 Executor（实盘循环执行）
- 入口：`run_executor_loop.py`（循环调 `run_executor.py`）
- 关键行为：
  - 读取 `reports/execution_plan_YYYYMMDD.csv`
  - 下单/挂单/撤单，写入 `executor_events.jsonl`
  - 风控/对账写入 `risk_events.jsonl`、`reconciliation_report.jsonl`、`healthcheck.json`
 
### 2.3 Gates（验收/闸门）
- M5（策略宇宙与稳健性）：`python tools/m5_gate.py`
- M6（soak 稳定运行）：`python tools/m6_soak_check.py <cfg>`
- Preflight（发布前检查）：`python tools/preflight_gate.py`
- Production gate（全链路闸门）：`python tools/production_gate.py`
 
配置文件：
- M6 smoke（约 5 分钟）：[m6_acceptance_smoke.json](file:///e:/quant-sosofl/configs/m6_acceptance_smoke.json)
- M6 2 小时（默认）：[m6_acceptance.json](file:///e:/quant-sosofl/configs/m6_acceptance.json)
- M6 24 小时（生产门槛）：[m6_acceptance_24h.json](file:///e:/quant-sosofl/configs/m6_acceptance_24h.json)
 
## 3. 配置说明（交接给对方的“需要知道的”）
 
### 3.1 生产配置（prod）
- Pipeline 配置：[daily_pipeline_prod_live.json](file:///e:/quant-sosofl/configs/daily_pipeline_prod_live.json)
  - 成本压力：`rank.cost_stress`（fee+1bps、slippage+3bps、成本后收益下限 0）
  - walk-forward：`rank.walk_forward.segments=3` 且 `min_pos_frac=0.666`
  - 稳定过滤：`rank.stability_filters.*`（含 WF 门槛）
 
### 3.2 测试网配置（testnet）
- Pipeline（testnet 口径已对齐保守选币口径）：[daily_pipeline_testnet_live.json](file:///e:/quant-sosofl/configs/daily_pipeline_testnet_live.json)
- 启动脚本（PowerShell）：[start_testnet_live.ps1](file:///e:/quant-sosofl/scripts/start_testnet_live.ps1)
 
### 3.3 风控策略
- 风控策略文件（默认）：[risk_policy_prod.json](file:///e:/quant-sosofl/configs/risk_policy_prod.json)
- 关键字段：
  - `actions.halt.*`：HALT 时动作（通常会撤单）
  - recon/risk 的阈值与 allowlist（如 position_not_in_plan_allowlist）
 
## 4. 标准运行流程（Windows / PowerShell）
 
### 4.1 生成执行计划（testnet 或 prod 均适用）
1) 设置环境变量并运行 pipeline（示例：testnet）
 
```powershell
$env:PYTHONPATH='E:\quant-sosofl'
$env:PIPELINE_CONFIG='configs/daily_pipeline_testnet_live.json'
$env:SKIP_EXECUTOR_ON_PIPELINE='1'
python run_daily_pipeline.py
```
 
产物：`reports/execution_plan_YYYYMMDD.csv`
 
### 4.2 启动 executor loop（testnet）
```powershell
$env:PYTHONPATH='E:\quant-sosofl'
$env:PIPELINE_CONFIG='configs/daily_pipeline_testnet_live.json'
python run_executor_loop.py
```
 
### 4.3 标记 soak 起点（建议）
```powershell
python tools/m6_soak_start.py
```
 
## 5. 验收（Gates）与判定标准
 
### 5.1 M5（选币/稳健）验收
```powershell
python tools/m5_gate.py
```
期望输出：`M5_GATE GO`
 
### 5.2 M6（soak）验收
- Smoke（约 5 分钟）：
 
```powershell
python tools/m6_soak_runner.py 15 15 configs/m6_acceptance_smoke.json
```
 
- 2 小时（默认）：
 
```powershell
python tools/m6_soak_runner.py 150 30 configs/m6_acceptance.json
```
 
期望输出：`M6_SOAK_RUNNER PASS`
 
## 6. 常见故障与恢复（SOP）
 
### 6.1 `Risk halt: recon_error`
现象：
- `run_executor_loop.py` 输出 `Risk halt: recon_error`
- `reports/healthcheck.json` 中 `risk.mode=HALT` 或 `recon.severity=ERROR`
 
根因类别（按出现频率）：
- 缺失保护性止损（`MISSING_PROTECTIVE_STOP`）
- OMS 状态与交易所 open orders 短暂不一致（旧实现会把 `MISSING_OPEN_ORDER_FOR_INFLIGHT_STATE` 升级为 WARN）
 
恢复步骤（推荐顺序）：
1) 确认 `reports/reconciliation_report.jsonl` 最新一条 diffs 类型与 sample
2) 若是“缺失保护性止损”：
   - 重新生成执行计划（保证 STOP 行存在）
   - 重启 executor（让其自动补挂 STOP）
3) 若怀疑 OMS 状态脏：
   - 删除 `reports/oms_state.json` 后重启 executor（会重建状态）
 
### 6.2 “有仓位但没有 STOP”
现象：
- recon diff `MISSING_PROTECTIVE_STOP`
 
处理：
- executor 已实现“启动阶段优先补挂 STOP”（见 [run_executor.py](file:///e:/quant-sosofl/run_executor.py)），但前提是执行计划中存在 STOP 行。
- 若需强制清仓（谨慎）：使用 `tools/flatten_all_positions.py`
  - 需要显式确认环境变量 `CONFIRM_FLATTEN=YES`，并传 `--yes`。
 
### 6.3 执行计划不更新/ClientOrderId 冲突
处理：
- 先跑一遍 pipeline 生成新的 `reports/execution_plan_YYYYMMDD.csv`
- executor 侧若出现重复 cid，会尝试 query 并复用已有订单（降低重复下单风险）
 
## 7. 变更记录（本次交接相关）
- walk-forward 多窗口稳健性已接入 rank 输出与 stable whitelist 过滤：
  - [run_universe_rank.py](file:///e:/quant-sosofl/run_universe_rank.py)
  - [run_daily_pipeline.py](file:///e:/quant-sosofl/run_daily_pipeline.py)
- testnet pipeline 配置已同步“保守选币口径”：
  - [daily_pipeline_testnet_live.json](file:///e:/quant-sosofl/configs/daily_pipeline_testnet_live.json)
- Executor：启动阶段优先补挂保护性 STOP；并将“计划内订单的短暂缺失”降级为 INFO，避免误触发 recon_error：
  - [run_executor.py](file:///e:/quant-sosofl/run_executor.py)
- 新增工具：一键清仓（强制确认）：
  - [flatten_all_positions.py](file:///e:/quant-sosofl/tools/flatten_all_positions.py)
 
## 8. 安全与权限（必须遵守）
- 不要在任何对外文档/IM/工单中粘贴 API key/secret。
- Secrets 只通过安全的凭据管理系统分发（或本机安全存储）；禁止写入公开仓库与日志。
