---
title: Trae 账号切换交接（Universe8 白名单落地）
date: 2026-01-28
scope: profitability-first
---

# Trae 账号切换交接（Universe8 白名单落地）

本文档用于在切换 Trae 账号/新会话后，让新账号在不依赖任何历史聊天上下文的情况下，继续推进“盈利导向：选币/动态交易宇宙（20→8）”落地工作。文档不包含任何密钥/Token。

## 0. 当前结论（必须先对齐）

- 近期门禁失败的主因是最近 30d 的 breadth（盈利覆盖面）塌陷，不是“入场过滤器不够严”。
- Chop / trend_z 等入场过滤在 20 币全集上扫参均无法把 `[30d_ago,0d_ago] pos_ratio` 拉过 0.5；收紧会空转。
- 唯一有效杠杆是“交易宇宙”：从 20 币候选池里筛出在 base+stress、指定窗口都盈利的稳健白名单（8 币），从而通过矩阵门禁并具备上线条件。

## 1. 当前工作状态总结

### 1.1 已完成工作（可追溯证据）

- 固定白名单 8 币已落地为可被 pipeline 读取的文件：
  - [universe_active.csv](file:///e:/quant-sosofl/configs/whitelists/universe_active.csv)
- pipeline 支持固定白名单：`rank.fixed_whitelist_csv` 存在时跳过动态 rank，直接生成 trade_plan/execution_plan：
  - [run_daily_pipeline.py](file:///e:/quant-sosofl/run_daily_pipeline.py)
- 黑名单（BCH/LTC）已接入到 trade_plan 生成链路（防止 always_negative 币进入计划）：
  - [run_trade_plan.py](file:///e:/quant-sosofl/run_trade_plan.py)
- 新增 Universe8 配置（不覆盖原 prod/testnet 配置，便于回滚与对照）：
  - 测试网：[daily_pipeline_testnet_live_universe8.json](file:///e:/quant-sosofl/configs/daily_pipeline_testnet_live_universe8.json)
  - 生产：[daily_pipeline_prod_live_universe8.json](file:///e:/quant-sosofl/configs/daily_pipeline_prod_live_universe8.json)
- 白名单滚动更新工具闭环已落地（runner → matrix → whitelist → 写回 active.csv）：
  - [rolling_whitelist_update.py](file:///e:/quant-sosofl/tools/rolling_whitelist_update.py)
  - 便捷脚本：[update_universe_active_whitelist.ps1](file:///e:/quant-sosofl/scripts/update_universe_active_whitelist.ps1)
- 白名单生成工具增强：支持 `--deny-symbols` 与 `--out-csv`（可直接输出到 `configs/whitelists/universe_active.csv`）：
  - [symbols_whitelist_from_profitability_matrix_csv.py](file:///e:/quant-sosofl/tools/symbols_whitelist_from_profitability_matrix_csv.py)
- 风控补强：新增单币名义上限（`max_notional_per_symbol`），并新增 Universe8 专用风险策略文件：
  - 风控文件：[risk_policy_universe8.json](file:///e:/quant-sosofl/configs/risk_policy_universe8.json)
  - 执行器支持：[execute_plan.py](file:///e:/quant-sosofl/tools/execute_plan.py)
- 测试网 pipeline 已本地验证可生成 8 币 trade_plan（等权），证据样例：
  - [trade_plan_dynamic_7d_20260128.csv](file:///e:/quant-sosofl/reports/runs/20260128_170537_bfd66dec/trade_plan_dynamic_7d_20260128.csv)

### 1.2 当前进行中的任务

- 交付目标：将 Universe8 白名单从“回测可行”推进到“测试网实盘/准实盘可运行 + 产物口径稳定 + 具备上线 SOP”。
- 当前状态：配置与工具已落地并做了最小验证；下一步需要完成测试网 live execute 与观测闭环（见“待办事项”）。

### 1.3 已解决问题与待解决挑战

- 已解决：
  - 固定白名单路径下 pipeline 生成计划报错（`days_rank` 未定义）已修复并验证通过。
  - `DENY_SYMBOLS` 透传与剔除已生效（trade_plan 层面强制剔除）。
- 待解决挑战（盈利/安全相关）：
  - 白名单滚动更新后“自动门禁复验 + 留证据 + 可回滚”尚未自动化（目前是工具链齐备但需要人为串联）。
  - Universe8 集中度提升，需要配套“单币上限 + 总敞口 + 监控报警阈值”共同约束（已新增单币上限能力，但需要在运行 SOP 中固化）。

## 2. 环境配置信息

### 2.1 软件版本与依赖

- Python：建议 3.11+（本工作区曾使用 3.11.9）
- 依赖清单： [requirements.txt](file:///e:/quant-sosofl/requirements.txt)
- 安装：
  - `python -m venv .venv`
  - `pip install -r requirements.txt`

### 2.2 关键环境变量（不含任何密钥）

常用（Windows 本地验证）：
- `PYTHONPATH=E:\quant-sosofl`
- `PIPELINE_CONFIG=configs/daily_pipeline_testnet_live_universe8.json`（或 prod 版本）
- `OUTPUT_DIR`（可选；默认写 `reports/`，生产通常指向固定目录）
- `SKIP_EXECUTOR_ON_PIPELINE=1`（仅生成计划、不下单）
- `RISK_POLICY_PATH=configs/risk_policy_universe8.json`（推荐 Universe8 使用）

执行相关（测试网 live execute）：
- `BINANCE_TESTNET=1`
- `EXECUTOR_MODE=live`
- `APPLY_EXECUTION_PLAN=1`
- `CONFIRM_EXECUTE_PLAN=1`（或 `CONFIRM_LIVE=1`，用于明确授权下单）

### 2.3 Secrets（敏感数据）存储位置与访问方式

不得提交到仓库。允许的方式：
- 直接环境变量：`BINANCE_API_KEY` / `BINANCE_API_SECRET`
- 或指向 secrets 文件：`BINANCE_SECRETS_FILE=<path>`（格式示例： [binance_secrets.example.json](file:///e:/quant-sosofl/docs/binance_secrets.example.json)）

### 2.4 测试环境 vs 生产环境差异（关键点）

- 测试网：
  - `BINANCE_TESTNET=1`
  - `PIPELINE_CONFIG=configs/daily_pipeline_testnet_live_universe8.json`
- 生产：
  - `BINANCE_TESTNET=0`
  - `PIPELINE_CONFIG=configs/daily_pipeline_prod_live_universe8.json`
  - 强烈建议先在测试网通过一轮 “计划生成 + execute + 产物齐全 + 无 NO-GO 告警” 再切换。

## 3. 代码库交接

### 3.1 访问权限与分支策略（需人工在平台侧完成）

本助手无法直接变更外部系统权限。交接人需确保新 Trae 账号具备：
- 代码仓库 read/write 权限（至少能拉取与提交 PR）
- CI/门禁查看权限（如有）
- 服务器 SSH/运维权限（如需要推进到投产）

建议策略（项目管理层面）：
- Universe8 相关改动建议集中在单独分支（如 `feat/universe8-whitelist`），便于 review/回滚。

### 3.2 关键模块与调用关系（本次交接范围）

核心链路（固定白名单模式）：
- [run_daily_pipeline.py](file:///e:/quant-sosofl/run_daily_pipeline.py) → 读取 `rank.fixed_whitelist_csv`
- [run_trade_plan.py](file:///e:/quant-sosofl/run_trade_plan.py) → 读取 `WHITELIST`，应用 `DENY_SYMBOLS`，截断到 `MAX_POSITIONS`
- [run_daily_instructions.py](file:///e:/quant-sosofl/run_daily_instructions.py)
- [run_execution_plan.py](file:///e:/quant-sosofl/run_execution_plan.py)
- executor loop 下单入口： [run_executor_loop.py](file:///e:/quant-sosofl/run_executor_loop.py) / 单次： [run_executor.py](file:///e:/quant-sosofl/run_executor.py)
- 风控执行： [execute_plan.py](file:///e:/quant-sosofl/tools/execute_plan.py)（读取 `RISK_POLICY_PATH`）

### 3.3 代码规范与 review（建议）

- 不在日志/事件中输出 secrets。
- 以 `OUTPUT_DIR` 产物为事实源，改动必须能用产物自证。
- 任何会影响实盘下单的变更，必须先跑测试网 smoke/soak 或至少 production_gate smoke（参考： [ops_runbook.md](file:///e:/quant-sosofl/docs/ops_runbook.md)）。

## 4. 数据资源说明

### 4.1 数据源

- 行情数据：Binance（历史 K 线由 data_feed 拉取）
- Universe 候选池：Binance `exchange_info + ticker_24hr` 按 quoteVolume TopN（参考： [run_universe_rank.py](file:///e:/quant-sosofl/run_universe_rank.py)）

### 4.2 回测/分析产物（用于选币与门禁证据）

20 币候选池缓存（用于扫参/对照）：
- [symbols_whitelist_cache_20_20260128.csv](file:///e:/quant-sosofl/reports/whitelists/symbols_whitelist_cache_20_20260128.csv)

稳健白名单生成证据（从矩阵 CSV 筛选）：
- [symbols_whitelist_robust_1769617473340.json](file:///e:/quant-sosofl/reports/whitelists/symbols_whitelist_robust_1769617473340.json)

门禁证据（8 币通过）：
- [profitability_symbol_matrix_1769617508587.json](file:///e:/quant-sosofl/reports/backtests/profitability_symbol_matrix_1769617508587.json)

20 币全集对照（失败）：
- [profitability_symbol_matrix_1769616857688.csv](file:///e:/quant-sosofl/reports/param_sweep/fast_slow_sc4_sp20/run_1769616827140/24_72/backtests/profitability_symbol_matrix_1769616857688.csv)

## 5. 模型与算法文档（本次涉及的口径）

- 门禁标准（矩阵口径）：[profitability_backtest_matrix_acceptance.json](file:///e:/quant-sosofl/configs/profitability_backtest_matrix_acceptance.json)
- 策略与盈利迭代 SOP（建议阅读顺序）：
  - [profit_playbook.md](file:///e:/quant-sosofl/docs/profit_playbook.md)
  - [profitability_backtest.md](file:///e:/quant-sosofl/docs/profitability_backtest.md)

## 6. 运行与部署指南（最小可复现）

### 6.1 本地只生成计划（不下单）

```powershell
$env:PYTHONPATH = "E:\quant-sosofl"
$env:PIPELINE_CONFIG = "configs/daily_pipeline_testnet_live_universe8.json"
$env:SKIP_EXECUTOR_ON_PIPELINE = "1"
python run_daily_pipeline.py
```

验证 trade_plan 是否为 8 币等权：
- 检查 `reports/runs/<run_id>/trade_plan_dynamic_7d_YYYYMMDD.csv`

### 6.2 测试网 live execute（建议交接后第一优先）

入口脚本（已包含 `RISK_POLICY_PATH`）：
- [start_testnet_live_execute_universe8.ps1](file:///e:/quant-sosofl/scripts/start_testnet_live_execute_universe8.ps1)

运行前必须满足：
- 环境具备 BINANCE 测试网 key/secret
- 明确授权：`CONFIRM_EXECUTE_PLAN=1`（或 `CONFIRM_LIVE=1`）

### 6.3 白名单滚动更新（每周/双周）

人工运行：
- [update_universe_active_whitelist.ps1](file:///e:/quant-sosofl/scripts/update_universe_active_whitelist.ps1)

注册 Windows 任务计划（每周）：
- [register_update_universe_active_whitelist_task.ps1](file:///e:/quant-sosofl/scripts/register_update_universe_active_whitelist_task.ps1)

## 7. 后续里程碑、关键依赖项与风险点

### 7.1 推荐里程碑（按盈利优先）

1) 测试网 live execute ≥ 2h（带产物）并通过 smoke/fast_gate（或至少无严重 NO-GO）  
2) 白名单滚动更新 SOP 固化（更新→门禁复验→人工确认→上线）  
3) 生产灰度（小敞口/短窗口），并用日报/归因/成本偏差验证收益质量  

### 7.2 关键依赖项

- Binance API 可用性与时间同步（TIME_SKEW）
- 产物目录可写（OUTPUT_DIR）
- 新 Trae 账号具备 repo/服务器/任务计划权限（平台侧配置）

### 7.3 风险点与缓释

- 过拟合风险：白名单来自历史窗口；缓释：采用滚动更新 + 保留最小样本下限（`--min-symbols`）+ 复验门禁。
- 集中度风险：8 币集中度提升；缓释：`max_total_notional` + `max_notional_per_symbol` + `max_positions_count`。
- 更新失误风险：自动更新把白名单更新为空或过窄；缓释：`min_symbols`、更新后必须跑门禁复验并留证据。

## 8. 未解决 bug / 已知问题清单

- 当前未发现阻断性 bug（pipeline 生成计划已验证可跑通）。
- 建议新增的工程项（非 bug，但能显著降低运营成本）：
  - 滚动更新完成后自动触发 `production_gate`（或矩阵门禁）并写入 `reports/whitelist_updates/run_*/gate.json` 形成闭环证据。

## 9. 交接会议（面对面确认）建议

本助手无法直接发起会议邀请，但给出可执行的会议议程与材料清单。建议 45 分钟：

- 5m：目标对齐（盈利优先、Universe8 为当前主线）
- 10m：现场演示（testnet pipeline 生成计划 + trade_plan 核验 + dry-run 执行）
- 10m：滚动更新演示（生成新白名单 + 写回 active.csv + 回滚方式）
- 10m：风险与风控参数确认（总敞口/单币上限/黑名单）
- 10m：行动项分配（谁在何时完成 testnet live execute / 监控 / 上线评审）

会议前需准备材料：
- 本文档
- 最新门禁证据（8 币矩阵通过的 JSON/CSV）
- 运行日志或 `OUTPUT_DIR` 产物截图（healthcheck / risk_events / executor_events）

## 10. 项目管理系统与团队通知（模板）

本助手无法直接操作外部项目管理系统/IM 工具。请按下列模板执行：

- 任务状态更新模板（Jira/飞书项目/Notion）：
  - 标题：Universe8 白名单落地（Trae 账号切换交接）
  - 状态：In Review / Ready for Testnet Live Execute
  - 证据链接：贴上本文档 + 门禁通过的 matrix_json 路径
  - 指派：新 Trae 账号负责人
  - 下一步：Testnet live execute ≥2h + 产物验收（health/recon/risk/pnl）

- 团队通知模板（群消息）：
  - “账号切换：后续所有 Universe8 白名单相关推进由 <Trae账号> 继续负责；请将 Review/反馈/运行问题同步到该账号线程。现阶段目标：测试网 live execute 验证与滚动更新 SOP 固化。”

