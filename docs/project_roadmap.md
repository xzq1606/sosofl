# 项目后续方案（quant-sosofl）

## 目标与约束

目标：把系统从“能跑/能验收（M5）”推进到“可长期稳定运行（M6+）、可快速迭代 alpha、可安全运维”的状态。

硬约束（优先级从高到低）：
- 安全优先：不引入能误操作改坏仓库/配置/服务的默认能力
- 稳定优先：先把 NO-GO 的常见根因做成自动处置/证据化
- 迭代优先：策略升级必须伴随回归门槛与可观测性

## 当前状态（基线）

已有能力（以 `reports/` 为准）：
- Gate：`tools/m5_gate.py`、`tools/milestone_check.py` 跑通，`m5_drill_runner.py` 有演练产物
- 风控：私有 API / connectivity / time skew 均可分类降级，`risk.reason` 细化到 `*_failed:<CATEGORY>`
- 观测：`healthcheck.json`、`risk_events.jsonl`、`executor_events.jsonl`、`reconciliation_report.jsonl` 等产物链条闭合
- 工具：MCP（SSH stdio）已能稳定接入 Trae，并默认 SAFE_MODE 只读 + 审计日志

## 里程碑路线（推荐顺序）

### Phase A（0–2 周）：让系统“默认稳定”

交付物：
- 运维最小闭环：M6 smoke/2h/24h 通过率可视化、告警节流、自动恢复策略（非交易逻辑）
- MCP 安全收敛：默认只读 + 审计，写权限显式开启（短时）
- 执行链路质量：fills/cancel/slippage 指标稳定产出，出现异常可直接定位到“原因+证据”

建议实现点：
- 告警分级：按 `risk.reason` 的 `CATEGORY` 决定严重度与动作（仅告警/暂停/停止）
- 自动补救策略：对 `RATE_LIMIT`、`NETWORK_TIMEOUT` 这类可恢复问题，优先 ONLY_REDUCE + 退避重试；对 `AUTH/RESTRICTED/TIME_SKEW` 直接 HALT
- 运行时自检：把 smoke（5–10 分钟）固定为每次改动后的最低门槛

验收标准（建议写进配置/工具输出）：
- M6 smoke 连续 N 次通过（例如 3 次）
- 2h soak 期间 risk 不反复震荡（ONLY_REDUCE/HALT 有明确原因与证据）
- “准备中/客户端关闭”类 MCP 问题不再出现（用 smoke test 兜底）

### Phase B（2–6 周）：让策略迭代“可控且可回归”

交付物：
- 策略组合化：不只单策略；至少 2–3 条策略在同一执行链路下共存（共享风控/对账/观测）
- 组合层预算：品种/相关性/资金费/波动等维度的风险预算约束（防止风险因子集中）
- 归因与对比：产物能说明“收益来自哪里、成本是什么、风险暴露是什么”

建议实现点：
- FundingCarry 升级：资金费率过滤、方向一致性、流动性过滤、动态仓位（与成本压力对齐）
- 组合约束：max_total_notional 之外增加 per-symbol、per-sector（或相关性簇）上限
- 回测/实盘对齐：把关键假设（fee/slippage）固化到配置并记录 hash

验收标准：
- 新策略上线必须通过：fast_gate + M5 + 指定时长 M6（smoke/2h）
- 策略升级后，关键指标（取消率/滑点/回撤）不劣化到阈值之外

### Phase C（6–12 周）：让系统“能投产、能复制”

交付物：
- 部署与回滚标准化：一键部署/回滚（含配置版本、可重复恢复）
- 观测面板：关键指标（PnL、risk mode、API fail 分类、recon severity、执行质量）面板化
- 更强韧性演练：把网络/限频/时间漂移/交易所短暂不一致做成常态演练并自动产出证据

验收标准：
- 24h soak 稳定通过（按 `configs/m6_acceptance_24h.json` 或等价门槛）
- 出现异常时 MTTR 显著降低（从“手工排查”变成“按证据链定位”）

## 运维与安全（必须长期坚持）

- Secrets 只在环境变量/安全存储中传递，不落盘不入库
- MCP 默认只读：需要写操作时用 `--unsafe` 显式开启，并保留审计
- 所有关键动作必须有证据：写入 `reports/*jsonl` 或 `healthcheck.json`（可回放/可对账）

## 建议的“下一个可执行任务”

如果现在要继续推进，推荐先做最小闭环的两件事：
- 告警分级与节流（基于 `risk.reason:*` 与 failures 明细）
- M6 smoke/2h 的稳定运行与回归（把“稳定”做成默认）

