# Trae 账号切换交接（保留上下文）

本文件用于在切换 Trae 账号/新会话后，快速恢复本项目当前状态与最近改动点（不包含任何密钥/Token）。

## 项目当前关键结论

- 系统目标：从“能跑/能验收（M5）”推进到“可长期稳定运行（M6+）、可观测、可回滚、可安全运维”。
- 事件证据链：以 `reports/healthcheck.json`、`reports/risk_events.jsonl`、`reports/alerts.jsonl` 为单一事实来源。

## 最近已落地的改动（重要）

### 1) 风控：多失败类别合并 + 记录最终动作

- 多失败类别动作合并规则：同一轮出现多个失败类别时，`HALT` 优先于 `ONLY_REDUCE`。
- `risk.reason` 细化：`connectivity_failed:<CATEGORY>`、`api_fetch_failed:<CATEGORY>`。
- 私有 API/连通性失败会写入最终 action 到：
  - `reports/healthcheck.json`（`api.action`、`connectivity.action` + failures 明细）
  - `reports/risk_events.jsonl`（`api_failure.action`、`connectivity_failure.action`）
- 相关文件：
  - [run_executor.py](file:///e:/quant-sosofl/run_executor.py)
  - [risk_policy.json](file:///e:/quant-sosofl/configs/risk_policy.json)
  - [risk_policy_prod.json](file:///e:/quant-sosofl/configs/risk_policy_prod.json)

### 2) MCP：默认只读 SAFE_MODE + 审计

- MCP 通过 SSH stdio 直连远端 python，避免 bash 吞协议导致“准备中/客户端关闭”。
- 默认只读（SAFE_MODE）：只提供 `fs_list/fs_read/run`；写入类工具需 `--unsafe` 临时开启。
- 审计：默认写入 `reports/mcp_audit.jsonl`。
- 相关文件：
  - [mcp_server.py](file:///e:/quant-sosofl/tools/mcp_server.py)
  - [mcp_smoke_test.py](file:///e:/quant-sosofl/tools/mcp_smoke_test.py)
  - [mcp_setup.md](file:///e:/quant-sosofl/docs/mcp_setup.md)

### 3) 告警推送：默认关闭 + 仅大事（CRITICAL）+ 多渠道

- 推送默认关闭：除非显式 `ALERT_NOTIFY_ENABLED=1`，否则不会推送。
- 默认只推送大事：`ALERT_NOTIFY_MIN_SEVERITY=CRITICAL`（避免无事打扰）。
- 渠道：
  - `telegram`（国外可用）
  - `serverchan`（微信 Server酱）
  - `webhook`（企业微信/飞书/钉钉/通用）
- 同类节流：默认 300 秒同类只推一次；状态文件 `reports/telegram_notifier_state.json`。
- 已接入：
  - supervisor 关键阶段会触发 notifier
  - m6_watch 写 alerts/incident 后会触发 notifier
- 相关文件：
  - [telegram_notifier.py](file:///e:/quant-sosofl/tools/telegram_notifier.py)
  - [supervisor.py](file:///e:/quant-sosofl/tools/supervisor.py)
  - [m6_watch.py](file:///e:/quant-sosofl/tools/m6_watch.py)
  - [ops_runbook.md](file:///e:/quant-sosofl/docs/ops_runbook.md)

### 4) auto_remediate：自动 unpause 条件修复

- 修复 `pause_and_smoke` 的自动恢复判定，使其在 smoke 通过且关键健康指标 OK 时可以自动 `ops_pause off`。
- 相关文件：[auto_remediate.py](file:///e:/quant-sosofl/tools/auto_remediate.py)

### 5) 盈利主线：Universe8 白名单落地（20→8）

- 结论：入场过滤（chop/trend_z 等）在 20 币全集上无法过门禁；“选币/交易宇宙”是唯一有效杠杆。
- 固定白名单文件：
  - [universe_active.csv](file:///e:/quant-sosofl/configs/whitelists/universe_active.csv)
- pipeline 支持 `rank.fixed_whitelist_csv`（存在则跳过动态 rank）：
  - [run_daily_pipeline.py](file:///e:/quant-sosofl/run_daily_pipeline.py)
- 黑名单剔除（BCH/LTC）：`instructions.deny_symbols` → `DENY_SYMBOLS` → trade_plan 剔除：
  - [run_trade_plan.py](file:///e:/quant-sosofl/run_trade_plan.py)
- Universe8 配置：
  - [daily_pipeline_testnet_live_universe8.json](file:///e:/quant-sosofl/configs/daily_pipeline_testnet_live_universe8.json)
  - [daily_pipeline_prod_live_universe8.json](file:///e:/quant-sosofl/configs/daily_pipeline_prod_live_universe8.json)
- 滚动更新工具（runner→matrix→whitelist→写回 active.csv）：
  - [rolling_whitelist_update.py](file:///e:/quant-sosofl/tools/rolling_whitelist_update.py)
- 风控：新增 `max_notional_per_symbol` + Universe8 专用风险策略：
  - [risk_policy_universe8.json](file:///e:/quant-sosofl/configs/risk_policy_universe8.json)

详细交接文档见：
- [07_trae_account_switch_universe8.md](file:///e:/quant-sosofl/docs/handover/07_trae_account_switch_universe8.md)

## 不要在新会话里做的事（安全）

- 不要把任何 SendKey / Token / Secret 粘贴到聊天里。
- 若密钥在聊天中出现过，视为泄露并重置。

## 快速自检命令（本地）

- 语法检查：
  - `python -m py_compile run_executor.py tools/mcp_server.py tools/telegram_notifier.py tools/auto_remediate.py`
- MCP 冒烟：
  - `python tools/mcp_smoke_test.py --timeout-sec 5 -- python tools/mcp_server.py`

## 方案文档入口

- 后续路线图：[project_roadmap.md](file:///e:/quant-sosofl/docs/project_roadmap.md)
- 项目简报：[project_brief.md](file:///e:/quant-sosofl/docs/project_brief.md)
