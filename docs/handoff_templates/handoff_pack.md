# Handoff Pack（交接包模板）

目的：让接手团队在不依赖口述的情况下，能快速回答：现在跑得怎么样、风险在哪里、该看什么证据、出了事怎么止血。

## 0) 项目边界（固定口径）

【项目最终目标（一句话）】  
全自动 Binance 智能做空盈利性量化系统：无人值守、可观测、可审计、可回滚；收益为王但不牺牲安全与证据链。

【非目标（避免跑偏）】  
- 不是手工交易辅助工具；不是主打做多；不是“只追收益不管风控/回滚”
- 不是只写策略研究不落地到可运行/可验收链路

【成功验收口径】  
- 自动化：能在 server 上无人值守持续运行（systemd/timer 正常，产物持续推进）
- 安全：无泄露 secrets；异常时能止血（pause/only-reduce/rollback）且有证据链
- 可观测：关键产物齐全且新鲜（healthcheck / events / gate reports / daily_reports）
- 盈利性：在 testnet→mainnet canary→放量阶梯上，净收益/成本/执行质量指标可复现、可解释（用 daily_status / attribution / exec_quality / cost_redline 产物证明）

【硬约束】  
- 默认允许读全仓、改代码/脚本/配置并做最小验证；不要引入新依赖
- 绝不输出/记录任何真实密钥；涉及 secrets 只写路径与字段名
- 所有结论必须给证据：产物路径 + 时间戳字段 + gate report

【事实层】  
- 文档系统：MkDocs（docs/ + mkdocs.yml，构建产物 .site/）
- 运行进度/证据链：以服务器 OUTPUT_DIR 为准（例如 /var/lib/quant-sosofl/phase_e_current）
- Gate/裁判产物：acceptance_runs/<run_id>/production_gate_report.json、daily_reports/phase_e_auto_conclude_latest.md

## 0.1 系统全景与最小闭环（交接必读）

- 系统全景（一页）：[system_panorama_one_pager.md](file:///e:/quant-sosofl/docs/system_panorama_one_pager.md)
- 最小闭环命令（testnet：计划→执行→门禁→一页结论）：见 system_panorama_one_pager.md 第 4 节

## 1) 当前运行态（Facts）

- OUTPUT_DIR：
- 最近一次 healthcheck 时间戳：
- 最近一次 decision_bundle 时间戳：
- systemd/任务计划关键项是否正常：

## 2) 今日结论（裁判口径）

- decision：
- action：
- reasons（可直接复述）：
- suggested_actions（下一步最小动作）：

## 3) 关键证据（Evidence）

- production_gate_report 路径：
- error_budget_report 路径：
- daily_reports 关键文件路径：
  - phase_e_auto_conclude_latest.json|md
  - daily_status_simple.md

## 4) 风险地图（换人最容易踩坑的地方）

- 近期最常见的故障/异常类型：
- 近期最可能触发的失败模式（逼空/趋势反转/执行异常/交易所变更等）：
- 对应的止血动作入口（ops_pause/回滚/冻结）：

## 5) 本地 vs 服务器差异（必须说清楚）

- 哪些差异是“设计如此”（例如软链/OUTPUT_DIR 位置）：
- 哪些差异是“风险/偏差”（例如版本不一致/服务残留）：

## 6) 未完成事项

- TODO 1：
- TODO 2：

## 6.1 交付输出格式（必须遵守）

结论 → 改动清单（带文件路径）→ 验证结果（命令与关键输出）→ 风险与回滚 → 下一步

## 7) 交接胶囊（可复制）

- 本次目标：
- 现状诊断（确认了哪些事实）：
- 我做了什么（关键文件/入口）：
- 我没做什么（刻意不碰的范围）：
- 验证（跑了什么/看了哪些产物路径）：
- 结论（READY/HOLD/GO/NO-GO 等）：
- 证据三元组（路径 + ts_ms + gate report）：
- 风险与回滚（撤销步骤与影响范围）：
- 下一步（按优先级 1-3 条）：
