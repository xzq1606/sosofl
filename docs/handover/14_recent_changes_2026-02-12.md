# Recent Changes (2026-02-12)

## Phase E：做空系统长期化（数据质量 + 做空尾部风险 + 证据链）

- phase_e_pipeline_controller：新增 data_quality gate（默认 observe），并在缺失/过期时自动确保 `strategy_screening_report.json` 可用；相关产物写入 `decision_bundle.refs` 便于审计追溯。
- 新增 `tools/data_quality_report.py` + `configs/data_quality_policy.json`：对 screening 新鲜度、覆盖率、bar 覆盖等做统一判定，默认 WARN 不阻断；enforce 模式可给出 ONLY_REDUCE/升级阻断建议动作。
- 新增做空专属风险报告（默认 observe，先软门禁收集统计，再决定硬化阈值）：
  - `tools/squeeze_risk_report.py` + `configs/squeeze_risk_policy.json`：用“单 bar 上涨/波动”做代理识别挤仓/跳空风险。
  - `tools/funding_risk_report.py` + `configs/funding_risk_policy.json`：基于 `live_pnl_snapshot.jsonl` 估算 funding bps 的尾部与翻转风险。
  - `tools/liquidity_gate_report.py` + `configs/liquidity_gate_policy.json`：基于 exec/cost 产物的滑点/费用代理评估可执行性恶化风险。
- configs/phase_e_pipeline_policy：新增 gates 配置段 `data_quality/squeeze_risk/funding_risk/liquidity_gate`（LIVE 与 TESTNET 一致开启，默认 observe）。
- 证据链增强：`pipeline_report.json/decision_bundle.json` 增加 `producer/run_id` 与 `cfg_evidence`（cfg sha256 列表）；`execute_plan_result.json` 增加 producer 字段，便于排查“被哪个流程写盘/覆盖”的误判风险。
- 新增 `tools/jsonl_budget_report.py` + `configs/jsonl_budget_policy.json`：对关键 jsonl 文件体量做预算预警（提前发现 OOM/慢读风险）。
- phase_e_pipeline_controller + configs/phase_e_pipeline_policy：将 `jsonl_budget` 纳入 pipeline gate（默认 observe），并将 `jsonl_budget_report/jsonl_budget_summary` 写入 `pipeline_report.refs` 与 `decision_bundle.refs`。

## 文档：升级/回滚 SOP 与隐患对照表

- 更新 `docs/phase_e_rollout_runbook.md`：补齐“只读预检→snapshot→apply→snapshot→观察窗口”的升级/回滚 SOP，并新增 >=10 项 GO/NO-GO 清单（覆盖 data_quality/squeeze/funding/liquidity/jsonl_budget/cfg_evidence）。
- 新增 `docs/phase_e_short_hazards_matrix.md`：隐患→证据→动作对照表（做空无人值守的统一语言）。
- 新增 `docs/phase_e_control_plane_side_effects.md`：控制面脚本副作用清单（写盘/重启/systemd/互斥/证据与回滚落点一页化），用于审计与交接。

## 回归与验收

- 本地回归：新增单测覆盖 data_quality/jsonl_budget 与三类风险报告的基本行为，并完成 `python -m pytest` 全绿。
- 增强连续性体检：`tools/phase_e_continuity_check.py` 增加 income_cursor/daily_attribution/daily_summary 覆盖缺口诊断，并补充单测覆盖。
- oneclick_bundle：当 `phase_e_continuity_report.json` 存在时，text 输出会额外打印 `CONTINUITY ok=... issues=[...]`，便于值守快速发现“收益链路断流/日报缺口”。
- phase_e_pipeline_controller：每次运行都会生成 `phase_e_continuity_report.json` 并把路径挂到 `pipeline_report.refs`，确保 oneclick 输出的 CONTINUITY 始终有新鲜数据。
- Phase E 收益断流治理（方案 A）：TESTNET 不把 income 作为升级阻断信号（continuity gate 在 TESTNET enforce=false，且 income_stale_cap_sec=365d）；LIVE/主网 Canary 将 income_cursor_missing/stale 作为硬门禁（income_stale_cap_sec=12h，触发 continuity_no_go）。
- 日报缺口治理：新增 `tools/daily_reports_backfill.py` 支持 `report/stub/reconstruct`：先扫描可重建性，再对缺失日生成 stub 或在证据齐全时写入 reconstructed；连续性体检新增 `daily_summary_stub_days` 避免“用 stub 假装连续”。
- continuity 建议动作细化：当检测到 `daily_summary_missing_days` / `daily_summary_stub_days` 时，会提示执行 `daily_reports_backfill.py --mode report`，并分别给出 stub / reconstruct 的建议动作。
- oneclick_bundle：当 continuity 报告出现日报缺口类问题（missing/stub）时，`NEXT` 会优先提示 `daily_reports_backfill.py`（report/stub/reconstruct）而不是“continue soak”。

## 交接胶囊（GPT5.2 一键上手）

- 本次目标：补齐 Phase E 做空尾部风险与证据链增强，并固化可交接的运行/回滚口径。
- 现状诊断（确认了哪些事实）：data_quality 与 squeeze/funding/liquidity 风险报告已接入 pipeline（默认 observe）；decision_bundle/execute_plan 已输出 producer 与 cfg_evidence；jsonl_budget 预警已落地；本地 pytest 记录为全绿；服务器是否已更新需按部署 SOP 复核。
- 现状诊断补充（服务器正式版已核验）：已发布并切换到 `sync_20260212_191828`，并确认 `jsonl_budget` 已进入 `decision_bundle.refs`（见证据三元组）。
- 我做了什么（关键文件/入口）：`tools/phase_e_pipeline_controller.py`、`tools/execute_plan.py`、`tools/data_quality_report.py`、`tools/squeeze_risk_report.py`、`tools/funding_risk_report.py`、`tools/liquidity_gate_report.py`、`tools/jsonl_budget_report.py`；配置 `configs/*_policy.json` 与 `configs/phase_e_pipeline_policy.json`；单测 `tests/test_short_risk_reports.py`；文档 `docs/phase_e_rollout_runbook.md`、`docs/phase_e_short_hazards_matrix.md`。
- 我没做什么（刻意不碰的范围）：未改交易接口与下单逻辑；未执行线上放量/升档 apply（仍为 TESTNET）；未修改服务器权限与 secrets 配置。
- 验证（跑了什么/看了哪些产物路径）：本地 `python -m pytest` 全绿；服务器 `oneclick_bundle` 为 GO，且 `pipeline_report/decision_bundle` 已包含 `jsonl_budget_report` refs。
- 结论（READY/HOLD/GO/NO-GO 等）：READY（交接材料与本地回归就绪；服务器状态需补充核验）。
- 证据三元组（路径 + ts_ms + gate report）：`/var/lib/quant-sosofl/phase_e_current/decision_bundle.json` / `1770895476353` / `/var/lib/quant-sosofl/phase_e_current/acceptance_runs/20260212_112424_0c052334/production_gate_report.json`
- 风险与回滚（撤销步骤与影响范围）：回滚上述工具/配置/文档即可恢复旧逻辑；observe 默认不阻断，但若后续启用 enforce 需同步验收门槛。
- 下一步（按优先级 1-3 条）：1) 服务器按部署 SOP 验证 decision_bundle/refs/producer/cfg_evidence 与 production_gate_report 产物 2) 输出一条 oneclick status/bundle 作为证据三元组 3) 确认 mkdocs 导航包含最新 recent_changes。
