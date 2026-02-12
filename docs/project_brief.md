# 项目简报（quant-sosofl）

## 项目目标

最终目标：全自动 Binance 智能做空盈利性量化系统。  
本仓库用于把量化交易从“能跑”收敛到“可验收、可观测、可追溯、可投产”，核心原则：
- 一切以 `reports/` 产物为准（事实、证据、告警都落盘）
- 以 Gate/Milestone 把质量标准固化成可重复的命令
- 允许快跑（分钟级）与长跑（小时级/24h）并行推进，不降标准

## 当前进度（最近落地）

- 风控链路：连通性/API 私有探测支持分类动作合并（HALT 优先），并记录最终 action 到 `healthcheck.json` 与 `risk_events.jsonl`
- 风险原因：`risk.reason` 已细化为 `connectivity_failed:<CATEGORY>` / `api_fetch_failed:<CATEGORY>`，便于告警分级与排障
- MCP 运维入口：SSH stdio 接入稳定，默认 SAFE_MODE 只读 + 审计日志（需要写入时显式 `--unsafe`）
- 告警推送：默认关闭，仅 CRITICAL 才推送；支持 `telegram/webhook/serverchan` 多渠道与 300s 节流

## 你最常用的入口

- 单次执行：`python run_executor.py`
- 循环执行（持续产出事件/快照）：`python run_executor_loop.py`
- 一键验收（M0–M13 聚合口径）：`python tools/milestone_check.py`
- 生产准入门（聚合 M5–M8，支持 M6 smoke/2h/3h/24h 配置）：`python tools/production_gate.py`
- 分钟级快跑（改动后自检）：`python tools/fast_gate.py`（或 `--quick`）
- 测试网循环（PowerShell）：`scripts/start_testnet_live.ps1`
- 测试网单次烟测：`python tools/testnet_live_smoke.py`
- 每日状态产物：`python tools/daily_status.py`（输出 `reports/daily_status.json`）
- 紧急止血（只平仓）：`python tools/ops_pause.py on`（恢复：`off`）

更完整的运维入口见：`docs/ops_runbook.md`。
后续推进路线见：`docs/project_roadmap.md`。
账号切换交接见：`docs/trae_account_switch_handoff.md`。

## 关键目录与“真相产物”

- `configs/`：各里程碑验收阈值、risk policy、profiles
  - `configs/risk_policy.json`：风控规则（出现计划外持仓时默认进入 ONLY_REDUCE）
  - `configs/profiles/*.json`：smoke/prod 等组合开关
- `reports/`：所有验收与排障的依据
  - `healthcheck.json`：连通性/时间漂移/API 错误等最先看的健康证据
  - `live_pnl_snapshot.jsonl`、`live_pnl_daily.csv`：收益快照与日汇总
  - `reconciliation_report.jsonl`：对账差异证据
  - `risk_events.jsonl`、`executor_events.jsonl`：风控与执行链路事件证据
  - `m5_exec_quality_report.json`：执行质量检查结果
- `tools/`：gate、验收、检查、维护类工具脚本
- `scripts/`：Windows 任务计划/长跑/一键入口（.ps1）
- `src/`：策略、数据、回测/执行等核心代码

## 里程碑口径（M0–M13）

里程碑编号以 `docs/milestone_definitions.md` 为准：
- M0–M8：与现有 gate 一致（不改编号）
- M9–M13：顺延新增的投产能力（执行闭环、韧性演练、无人值守等）

推荐日常执行口径：
- 改动后分钟级自检：`python tools/fast_gate.py --quick`
- 合并前 smoke：`python tools/production_gate.py --profile smoke`
- 2h/3h/24h Soak：先 `python tools/m6_soak_start.py` 再 `python tools/production_gate.py --m6-cfg configs/m6_acceptance_2h.json`（或 3h/24h）

## 运行与排障的最短路径

1. 看 `reports/healthcheck.json`：连通性、时间漂移、API 错误是不是先爆了
2. 看 `reports/reconciliation_report.jsonl`：差异类型与严重度
3. 看 `reports/risk_events.jsonl`：是否进入 ONLY_REDUCE/HALT，原因是什么
4. 看 `reports/executor_events.jsonl`：是否有 CANCEL/STOP/HALT 等动作证据

对应的详细排障顺序与解释见：`docs/ops_runbook.md`。

## Secrets/环境变量（原则）

- 不要把任何 key/token 写进仓库
- 示例配置参考：`secrets/binance.example.json`
- 告警推送默认关闭（避免无事打扰），仅在显式启用时生效：
  - `ALERT_NOTIFY_ENABLED=1`
  - `ALERT_NOTIFY_MIN_SEVERITY=CRITICAL`（默认 CRITICAL，只推送大事）
  - `ALERT_NOTIFY_CHANNEL=telegram|webhook|serverchan`
  - Telegram：`TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID`
  - Webhook：`ALERT_WEBHOOK_URL`（可选：`ALERT_WEBHOOK_PROVIDER=wecom|feishu|dingtalk|generic`、`ALERT_WEBHOOK_SECRET`）
  - 微信（Server酱）：`ALERT_SERVERCHAN_SENDKEY`
  - 告警器：`tools/telegram_notifier.py`（读取 `reports/alerts.jsonl` + `reports/risk_events.jsonl`）

## 把旧账号“记录接入”到本仓库（用于上下文对齐）

本仓库已支持把导出的聊天记录做脱敏后导入成可检索文档（不覆盖账号数据）：
- 汇总文档：`docs/trae_history_ingested.md`
- 索引文件：`docs/trae_history_ingested.index.json`
- user226118751109 导入版：`docs/trae_history_user226118751109_ingested.md`（索引：`docs/trae_history_user226118751109_ingested.index.json`）
- 生成脚本：`python tools/ingest_trae_history.py <chat_readable目录> [更多chat_readable目录...] --out docs/trae_history_ingested.md`

## 我后续如何更快理解并推进

当你给我任务时，优先提供其中任意一个即可（越少越快）：
- 你要通过的 gate（例如：M6 smoke / M6 2h / production_gate smoke）
- 你关心的产物（例如：`reports/healthcheck.json` 或最近一次 `reports/runs/*/manifest.json`）
- 你正在运行的入口命令（例如：`python run_executor_loop.py` 或某个 `.ps1`）
