# 投产盈利完整步骤方案（从 M8 GO 到持续盈利）

本文件给出一套“工程可审计 + 风控可降级 + 盈利可验证”的投产步骤。目标不是一次性放量，而是把盈利验证做成可回归的发布列车：分钟级 → 小时级 → 长跑级 → 小资金灰度 → 放量。

## 总原则（必须遵守）

- 默认保守：任何不确定性先进入 ONLY_REDUCE 或 HALT，并留下事件证据。
- 先证明正确，再证明赚钱：先把执行闭环与韧性做成硬门槛（否则盈利数据无意义）。
- 分层门禁：迭代不被 3h/24h 长跑卡死，但投产必须通过生产级长跑。
- 证据优先：所有判断都必须能从 `reports/*` 产物复盘，不依赖截图或口头描述。

## 0. 术语与产物（你要盯住的“真相层”）

- 健康：`reports/healthcheck.json`
- 风险模式：`reports/risk_events.jsonl`
- 执行事件：`reports/executor_events.jsonl`
- PnL 快照：`reports/live_pnl_snapshot.jsonl` / `reports/live_pnl_daily.csv`
- 对账：`reports/reconciliation_report.jsonl`
- OMS 状态：`reports/oms_state.json`
- 执行质量：`reports/m5_exec_quality_report.json`

## 1. 分层准入（发布列车）

### 1.1 分钟级（每次改动/每次合并前必跑）

目标：确保基础链路、健康字段、执行质量、交接材料不退化。

- 推荐入口：`python tools/production_gate.py --profile smoke`
- 若 smoke 因为快照不新鲜/窗口不足 NO-GO：先跑一次短预热并验收（见 2.1）。

### 1.2 小时级（每天候选发布）

目标：把短时稳定性变成统计意义上的稳定（避免“偶然 PASS”）。

- 2h：`python tools/production_gate.py --profile soak_2h`
- 3h：`python tools/production_gate.py --profile soak_3h`

### 1.3 长跑级（上线/放量前必须）

目标：满足生产版 soak 的连续覆盖（时间型风险必须覆盖）。

- 生产门：`python tools/production_gate.py --profile prod`
- 放量/上线前：`python tools/production_gate.py --profile prod_24h`

注意：生产 profile 的 M6 是时间门（例如 3h/24h 覆盖）。不通过通常意味着“没跑够”，不是 bug。

## 2. 让门禁稳定 PASS（避免假阴性/白跑）

### 2.1 预热（刷新快照，避免 M5 snapshot_fresh）

任何 gate 前做一次刷新：

- `python run_executor.py`

如果你希望“自动跑到满足 smoke 的窗口覆盖”，用：

- `python tools/preflight_gate.py --m6-cfg configs/m6_acceptance_smoke.json`

### 2.2 Soak 起止管理（让窗口定义可控）

- 标记起点：`python tools/m6_soak_start.py --reset`
- 如需要冻结窗口（用于复盘/验收）：创建 `reports/m6_soak_end.json`（通常由 autoverify 脚本处理）

## 3. 风控与降级（投产前必须演练过）

### 3.1 一键止血与恢复（必须可用）

- ONLY_REDUCE：`scripts/emergency_only_reduce.ps1`
- 恢复开仓：`scripts/emergency_resume_entries.ps1`

验证方式（机器可查）：`reports/healthcheck.json` 中 `pause_entries` 与 `risk_events.jsonl` 的模式变化。

### 3.2 外部不确定性分级（网络/时间/交易所）

目标：网络失败、时间漂移等必须映射到明确动作：

- 失败 → ONLY_REDUCE / HALT（由 `configs/risk_policy.json` 控制）
- 健康字段必须可审计（healthcheck 内记录 connectivity 与时间偏移）

## 3.3 官方文档对齐（U 本位合约：避免实盘偏差）

你看到的 Spot 文档与 changelog 不能覆盖 U 本位合约的全部细节。正确做法是把“官方变更”工程化为可回归检查，而不是靠人工记忆。

投产前（以及每次升级 `binance-futures-connector` / 看到官方公告后）必须做：

- 对照官方 USDⓈ-M Futures 文档与 changelog：确认是否存在签名/编码/限频/字段变更
- 跑“签名端点 Canary”（只读，不下单）：验证不会出现 `INVALID_SIGNATURE`、时间戳错误、权限错误等
- 记录证据：Canary 输出落盘到 `reports/*`，并能被 gate 复用
- 建议默认启用“官方对齐监控”：当关键输入源发生变化时自动暂停开仓，直到你 ack 该变化（避免无人值守被 breaking change 击穿）
  - 运行：`python -m tools.binance_official_alignment_monitor --output-dir reports --enforce-only-reduce`
  - ack：`python -m tools.binance_official_alignment_monitor --output-dir reports --ack`（可加 `--resume-on-ack` 自动恢复开仓）

推荐写入上下文的来源链接（发布列车输入源）：

- General Info（含 Testnet Base URL）：https://developers.binance.com/docs/derivatives/usds-margined-futures/general-info
- Futures API Docs（镜像汇总页）：https://binance-docs.github.io/apidocs/futures/en/
- Base URL（prod）：https://fapi.binance.com
- Base URL（testnet）：https://demo-fapi.binance.com
- Derivatives Change Log（发布前必查，注意筛选 “USDⓈ-M Futures” 小节）：https://developers.binance.com/docs/derivatives/change-log
- Futures API Updates（公告示例页，便于订阅/排查）：https://www.binance.com/en/support/announcement/binance-futures-api-updates-2024-10-30-37f316ef883f4f739ba2cc821a3002fb
- API Updates（公告分类页）：https://www.binance.com/en-IN/support/announcement/api-updates?c=51&navId=51
- binance-futures-connector-python Releases：https://github.com/binance/binance-futures-connector-python/releases
- binance-futures-connector-python CHANGELOG：https://raw.githubusercontent.com/binance/binance-futures-connector-python/main/CHANGELOG.md

## 4. 执行闭环正确性（盈利之前必须过）

投产前建议把执行闭环门纳入准入（可开关）：

- 执行门检查：`python tools/m9_execution_check.py --output-dir reports --require-apply --require-no-order-errors --require-stops --max-age-sec 900`
- 启用（对 `production_gate`）：环境变量 `REQUIRE_EXECUTION_CHECK=1`
- 官方对齐门禁（可选加严）：环境变量 `REQUIRE_M21=1`（要求 `official_alignment_report.json` 新鲜且无未 ack 变化）

硬红线（任何一次触发都必须停止放量）：重复下单、漏止损、对账不可解释、PnL 不可追溯。

## 5. 韧性演练（把“异常处理”变成证据）

投产前至少跑一轮并保留报告：

- `python tools/m11_resilience_drill_runner.py --output-dir reports/drills/m11 --testnet --expect-time-skew-halt`

产物：`reports/drills/m11/m11_resilience_drill_report.json`

## 5.1 合约签名端点 Canary（建议每次投产前跑）

目标：用最小只读的签名请求，提前发现“签名规则/编码顺序/时间戳/权限”类偏差，避免实盘当天全挂。

- 入口：`python tools/binance_umfutures_signed_canary.py --testnet --output reports/canary/umfutures_signed_canary.json`
- 解释：该工具不会下单；它只调用合约账户的只读签名端点（例如 positionRisk/openOrders），并把错误分类与时间偏移写入报告。

## 6. 盈利验证路径（从 0 到 1）

### 6.1 先证明“边际收益 > 真实成本”

把盈利验证拆成两条线并行：

- 策略边：信号/过滤/持仓规则 → 用 `docs/profit_playbook.md` 的节奏迭代
- 成本边：滑点/撤单/部分成交/费率/资金费率 → 用执行质量报告持续跟踪

进入小资金灰度前，至少确保：

- 执行质量（M12）稳定 PASS
- 风控/降级演练（M11）PASS

### 6.2 小资金灰度（强约束）

建议分四档放量（每档至少运行 3–7 天，且每档都要跑小时级 gate）：

1) 极小名义敞口（只验证链路与成本）
2) 小仓位（验证收益是否被成本吞噬）
3) 中等仓位（验证回撤与异常期间行为）
4) 放量（仅当指标稳定达标）

每次放量必须有明确“回退条件”（触发则自动 ONLY_REDUCE 并停止扩张）。

建议将每档的风控限额与门禁 profile 绑定，避免“口头放量”：

- `--profile rollout_1k|rollout_5k|rollout_15k|rollout_25k`
- profile 内通过 `RISK_POLICY_PATH` 指向对应的风控限额文件（见 `configs/risk_policies/`），并由门禁产物留痕（`reports/acceptance_runs/*/acceptance_run.json`）。

### 6.3 周期性复盘（把收益变成可优化的闭环）

每周输出一份复盘（只看证据，不看感觉）：

- 收益分布：日收益、周收益、最大回撤、波动
- 成本占比：费用+滑点+资金费率
- 执行质量：撤单率、滑点分位数、达成度分布
- 异常清单：出现过哪些风险模式切换、原因与处置是否符合策略

## 7. 投产清单（Go/No-Go 最终裁决）

投产前必须同时满足：

- 分钟级：`production_gate --profile smoke` 连续多次稳定 GO
- 小时级：`production_gate --profile soak_2h`（或 3h）GO
- 长跑级：`production_gate --profile prod` GO（或 `prod_24h`）
- 执行闭环：M9 PASS（建议默认打开）
- 韧性演练：M11 PASS 且报告落盘
- 交接可用：runbook + 应急脚本 + 门禁可查

## 8. 你现在最短的“到盈利”路径（建议顺序）

1) 固化发布列车：确保 smoke 每次改动都能稳定 GO\n
2) 每日候选：2h/3h soak，让稳定性变成统计\n
3) 上线前：prod 或 prod_24h 长跑 GO\n
4) 小资金灰度：按四档放量，严守回退条件\n
5) 按周复盘：用真实成本与执行质量驱动策略改动\n
