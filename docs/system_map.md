# 系统图谱（模块边界 / 入口 / 产物 / 责任）

目标：让后续接手团队快速回答 4 个问题：

1) 系统从哪里启动？（入口）  
2) 每个模块负责什么？（边界）  
3) “真相”在哪些文件里？（产物契约）  
4) 出问题先看什么？（排障顺序）  

## 1) 模块分层（从外到内）

### 1.1 入口层（wiring）

- `run_executor_loop.py`：常驻循环，持续刷新运行态产物（health/risk/recon/pnl）
- `run_executor.py`：单次执行编排（会调用 `tools.*` 生成对账/执行质量/下单执行等）
- `run_daily_pipeline.py`：研究侧/离线流水线编排（rank/plan/report 等）
- `tools/quantctl.py`：统一命令入口（聚合常用能力，给运维/交接使用）

### 1.2 运维与门禁层（tools/）

- 运维控制面（写入少量状态）：`tools/ops_pause.py`（写 `ops_state.json`）
- Phase E 裁判与门禁：
  - `tools/production_gate.py`：验收门禁（GO/NO-GO + evidence）
  - `tools/phase_e_pipeline_controller.py`：每日“裁判汇总”（写 decision_bundle/pipeline_report）
  - `tools/phase_e_auto_conclude.py`：只出结论，不做升档写盘
  - `tools/phase_e_auto_upgrade.py`：升档写盘（默认半自动，需要显式开关）
- 报表与证据链：`daily_status/weekly_profit_review/pack_phasee_evidence/release_*`

### 1.3 核心逻辑（src/）

执行、风控、对账、记账的底层实现；入口层负责装配，tools 层负责验收与证据链。

## 2) 数据与产物（统一真相层）

### 2.1 统一根目录

- 所有“事实”以 `OUTPUT_DIR` 为根（生产默认：`/var/lib/quant-sosofl/phase_e_current`）

### 2.2 关键产物（必须理解）

- 运行态：
  - `healthcheck.json`：健康与暂停状态（pause_entries）
  - `risk_events.jsonl`：风险模式演化（ONLY_REDUCE/HALT 等）
  - `reconciliation_report.jsonl`：对账结果（对账失败直接否决放量）
  - `executor_events.jsonl`：执行事件流水
  - `alerts.jsonl`：告警流水（机器可审计）
- 盈利口径：
  - `live_pnl_snapshot.jsonl`：实时快照
  - `live_pnl_daily.csv`：日净收益（真实盈利裁判）
- 裁判口径：
  - `pipeline_report.json`：裁判计算过程（steps/refs/manifest）
  - `decision_bundle.json`：最终裁决（decision/action/reasons/suggested_actions/refs）
- 放量证据：
  - `acceptance_runs/<run_id>/production_gate_report.json`：每次验收门禁
  - `status_snapshot.json`：聚合快照（用于人类排障）
- 软门禁（用于挑选未来要硬化的门禁）：
  - `phase_e_soft_gate_report.json`
  - `soft_gate_events.jsonl`

## 3) 关键责任边界（避免“谁都能改一切”）

- “开仓/暂停/止血”只能通过 `ops_state.json` 控制面入口修改（避免多写者并发）
- “是否能放量/是否能升档”以 `decision_bundle.json` 为最终裁判，不以口头为准
- “升档写盘”默认半自动：
  - policy：`actions.auto_apply_upgrade=false`
  - `phase_e_auto_upgrade`：需 `PHASEE_ALLOW_AUTO_UPGRADE=1`

## 4) 标准排障顺序（盈利系统的经济风险优先）

1) `healthcheck.json` 是否刷新？`pause_entries` 是否被打开？  
2) `reconciliation_report.jsonl` 是否出现失败？（对账失败先止血）  
3) `risk_events.jsonl` 是否进入 ONLY_REDUCE/HALT？触发原因是什么？  
4) `decision_bundle.json` 的 decision/action/reasons 是否解释当前状态？  
5) 再看 `live_pnl_daily.csv` 与成本/执行质量报告，判断是“策略边”还是“成本边”问题。  

## 5) 最小闭环（交接团队 10 分钟能跑通）

```bash
python -m tools.quantctl phasee judge status-snapshot
python -m tools.quantctl phasee judge pipeline
python -m tools.quantctl phasee judge conclude --write-latest --write-alert
python -m tools.quantctl ops pause status
```

## 6) 责任矩阵（谁负责什么，写哪些文件，风险等级）

| 类别 | 模块/入口 | 主要职责 | 主要输入（只列关键） | 主要输出（写盘） | 失败优先级 |
|---|---|---|---|---|---|
| 执行 | `run_executor_loop.py` | 常驻刷新运行态；推动执行闭环 | `OUTPUT_DIR`、risk_policy、execution_plan | `healthcheck.json`、`risk_events.jsonl`、`reconciliation_report.jsonl`、`executor_events.jsonl`、`alerts.jsonl`、`live_pnl_*` | P0（不刷新=系统失明） |
| 执行 | `run_executor.py` | 单次执行编排（调用 tools 子步骤） | execution_plan、风控开关 | `execute_plan_result.json`、执行/对账/质量子报告 | P0（下单与对账错误） |
| 控制面 | `tools/ops_pause.py` | 人工止血/恢复开仓（唯一写入口） | `--reason`、控制面锁 | `ops_state.json` | P0（写错会误开/误停） |
| 门禁 | `tools/production_gate.py` | 读取产物，输出 GO/NO-GO 与证据 | `healthcheck`、recon、risk、plan、profile | `acceptance_runs/*/production_gate_report.json` | P1（误判会放行风险） |
| 裁判 | `tools/phase_e_pipeline_controller.py` | 汇总门禁/预算/护栏并生成裁决 | `healthcheck`、gates 报告、policy | `pipeline_report.json`、`decision_bundle.json`、软门禁产物 | P1（裁决不稳会影响放量） |
| 结论 | `tools/phase_e_auto_conclude.py` | 自动出 READY/HOLD 结论（无副作用） | gate runs、execute_plan_result | `daily_reports/phase_e_auto_conclude_latest.*` | P2（影响效率，不影响安全） |
| 放量 | `tools/phase_e_auto_upgrade.py` | 升档写盘（默认半自动） | acceptance_runs、policy/env、开关 | `/etc/quant-sosofl/env.phase_e`、override.conf、state/alerts | P0（资金规模变化） |
| 报表 | `tools/daily_status.py` | 日报聚合（PnL/成本/归因/审计） | `live_pnl_daily`、alerts、成本/归因输入 | `daily_status.json`、`daily_status_simple.md` | P2（影响可见性） |
| 报表 | `tools/weekly_profit_review.py` | 周复盘（趋势与稳定性） | 日报/PnL/成本/执行质量 | `weekly_profit_review.json` | P3（复盘延迟可接受） |
| 发布 | `scripts/release/*` + `tools/release_*` | 发布一致性与可回滚证据链 | release bundle、sha256sum、env/systemd | `evidence/releases/*`、verify 报告 | P0（错版上线） |

## 7) 角色视角入口（接手团队照这个跑）

### 7.1 运维（止血优先）

```bash
python -m tools.quantctl ops pause status
python -m tools.quantctl ops pause on --reason "investigate"
python -m tools.quantctl phasee judge status-snapshot
```

### 7.2 放量裁判（先出结论再动作）

```bash
python -m tools.quantctl phasee judge pipeline
python -m tools.quantctl phasee judge conclude --write-latest --write-alert
python -m tools.quantctl phasee gate production --profile rollout_300
```

### 7.3 报表复盘（盈利口径）

```bash
python -m tools.quantctl phasee report daily-status
python -m tools.quantctl phasee report weekly-profit
```

### 7.4 发布（一致性 + 证据链）

```bash
python -m tools.quantctl release verify --repo-dir /opt/quant-sosofl --sha256sum /opt/quant-sosofl/sha256sum.txt
python -m tools.quantctl release evidence --repo-dir /opt/quant-sosofl --release-id <release_id>
```
