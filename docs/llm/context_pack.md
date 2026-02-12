# LLM Context Pack（Trae / GPT-5.2 Max）

本文是给“在 Trae 里运行的 LLM”看的：目的不是教学，而是让模型在有限上下文里快速获得**正确入口、产物真相层、禁止事项、常用动作**。

补充：Trae GPT-5.2 Max 的专属作业手册见 `docs/llm/trae_gpt52_max_playbook.md`（模式选择、MCP 优先策略、A 输出与交接胶囊）。

## 0) 最高优先级原则（Production / 盈利导向）

- 这是量化交易系统，为了持续盈利而不是研究展示；任何动作都必须能回到 `OUTPUT_DIR` 证据链复盘。
- 资金安全 > 自动化便利：涉及“升档/放宽风险/写 systemd/env”的动作默认半自动，需要显式开关才允许执行。
- 真相层只认产物：不要用“日志片段/口头描述”替代 `decision_bundle.json / pipeline_report.json / alerts.jsonl` 等事实源。
- 代码/配置/流程改动默认同步更新 docs；qa_check 内置 DOCS_SYNC_CHECK，必要时用 `DOCS_SYNC_STRICT=1` 强制失败。

## 1) 系统入口（wiring）

- 常驻执行：`run_executor_loop.py`（持续刷新运行态产物）
- 单次执行：`run_executor.py`（编排下单/对账/执行质量等子步骤）
- Phase E 裁判汇总：`tools/phase_e_pipeline_controller.py`（写 `pipeline_report.json`、`decision_bundle.json`）
- 统一命令入口：`tools/quantctl.py`（建议用它聚合调用，减少零碎命令）

## 2) 统一真相层（OUTPUT_DIR 产物契约）

### 2.1 必看产物（P0）

- `healthcheck.json`：暂停状态（`pause_entries`）与新鲜度
- `risk_events.jsonl`：风险模式（ONLY_REDUCE/HALT）演化
- `reconciliation_report.jsonl`：对账流水（关注 ok/severity；对账失败=放量否决）
- `alerts.jsonl`：告警流水（机器可审计）
- `live_pnl_daily.csv`：日净收益（盈利裁判）

### 2.2 裁判与证据链（P1）

- `pipeline_report.json`：裁判过程（steps/refs/manifest）
- `decision_bundle.json`：最终裁决（decision/action/reasons/suggested_actions/refs/signals）
- `acceptance_runs/<run_id>/production_gate_report.json`：每次门禁验收结果
- `status_snapshot.json`：聚合快照（用于快速排障）

### 2.3 软门禁观测（P2）

- `phase_e_soft_gate_report.json`：若硬化将阻断的原因统计（不改变决策）
- `soft_gate_events.jsonl`：软门禁事件流水

## 3) 高风险写盘点（默认禁止自动化）

### 3.1 控制面写入口（止血）

- 唯一入口：`tools/ops_pause.py` 写 `ops_state.json`
- 约束：受控制面锁保护，避免多写者并发修改

### 3.2 升档写盘（放量）

- 入口：`tools/phase_e_auto_upgrade.py`
- 默认策略：半自动（不执行写盘升档）
  - policy：`configs/phase_e_pipeline_policy.json` 默认 `actions.auto_apply_upgrade=false`
  - 执行层：需要显式 `PHASEE_ALLOW_AUTO_UPGRADE=1` 才允许真实升档写盘

## 4) 标准排障顺序（经济风险优先）

1) `healthcheck.json` 是否刷新？`pause_entries` 是否被打开？  
2) `decision_bundle.json` 的 `signals.reconciliation` 是否失败？（对账失败先止血；必要时再点 refs.reconciliation_report）  
3) `decision_bundle.json` 的 `signals.only_reduce` 是否触发？（触发则禁止升级，并按 suggested_actions 止血/定位）  
4) `decision_bundle.json` 的 `signals.execute_plan` 是否 dry_run/过期/缺失？（会导致 m9_execution_check 等判定异常）  
5) `decision_bundle.json` 的 decision/action/reasons 是否解释当前状态？  
6) `decision_bundle.json` 的 `signals.exec_quality` / `signals.cost_deviation` 是否为 REGRESSION/LOW_SAMPLE？（先延长 soak/降档/关增强）  
7) 再看 `live_pnl_daily.csv` 与成本/执行质量报告，判断“策略边 vs 成本边”。  

## 5) LLM 常用动作（统一命令入口）

### 5.1 自检

```bash
python -m tools.quantctl qa run
```

### 5.2 止血/恢复开仓

```bash
python -m tools.quantctl ops pause on --reason "investigate"
python -m tools.quantctl ops pause off --reason "resume"
python -m tools.quantctl ops pause status
python -m tools.quantctl ops snapshot --pretty
```

### 5.2.1 一键汇总（最适合群内留痕）

```bash
python -m tools.quantctl oneclick bundle --output-dir $OUTPUT_DIR
```

### 5.3 Phase E：门禁 / 裁判 / 报表 / 放量

```bash
python -m tools.quantctl phasee gate production --profile rollout_300
python -m tools.quantctl phasee judge status-snapshot
python -m tools.quantctl phasee judge continuity --window-minutes 60 --write-alert
python -m tools.quantctl phasee judge pipeline
python -m tools.quantctl phasee judge conclude --write-latest --write-alert
python -m tools.quantctl phasee report daily-status
python -m tools.quantctl phasee report weekly-profit
python -m tools.quantctl phasee rollout upgrade --current-profile rollout_2k
python -m tools.quantctl phasee rollout profile-consistency
```

## 6) 禁止事项（模型常见错误）

- 不要把“dry-run 结果”覆盖真实执行证据：任何 `execute_plan --dry-run` 都可能造成误判，需隔离输出目录或明确 plan 文件。
- 不要为了“全自动”直接打开升档写盘：必须先满足硬门禁（对账/ONLY_REDUCE/执行质量红线）与证据链稳定。
- 不要新增会泄露 secrets 的日志字段；涉及密钥仅引用文件路径与字段名。

## 7) 服务器优先（最终落地与验收发生在服务器）

服务器是盈利发生的地方，因此**运行态事实**以服务器的 systemd 运行态与 `OUTPUT_DIR` 产物为准。

同时，发布契约要求：**本地验证通过后部署到服务器，服务器必须与本地 release 一致**；出现“不一致”属于发布失误/事故，不是常态，应立刻按服务器验收协议执行核验与止血。

推荐入口：

- 服务器落地验收协议：`docs/server_acceptance_protocol.md`
- 服务器核验清单：`docs/server_deploy_verification_checklist.md`
- 本地 vs 服务器差异对照：`docs/handover/local_vs_server_diff.md`

推荐命令（服务器执行）：

```bash
python -m tools.quantctl server acceptance --repo-dir /opt/quant-sosofl --sha256sum /opt/quant-sosofl/sha256sum.txt --run-production-gate --continuity-write-alert
```
