# 交接前检查清单（建议逐项打勾）

目标：让新接手的人在不依赖原作者的情况下，能完成“上线/回滚/定位问题/止血”的闭环。

## A. 访问与权限

- SSH 登录可用（无交互）：`ssh -i <key> -o BatchMode=yes root@<ip> "echo ok"`
- 服务器目录存在：`/opt/quant-sosofl`
- systemd 可用：`systemctl list-timers --all | grep quant-sosofl`
- secrets 已落地到 `/etc/quant-sosofl/env`（严禁提交仓库）
- MCP/Skills 运维入口可用（只读优先）：`docs/mcp_setup.md` + `docs/ops_oneclick_tools.md`

## B. 产物目录契约（关键）

- 生产固定产物目录：`OUTPUT_DIR=/var/lib/quant-sosofl`
- 开启严格模式：`OUTPUT_DIR_STRICT=1`
- 仓库根目录 `reports/` 软链到 `OUTPUT_DIR`（兼容旧路径与脚本）
- `LOCK_DIR` 与 `OUTPUT_DIR` 一致（避免锁漂移）

## C. 服务纳管与回滚能力

- 一键发布可用：`sudo bash /opt/quant-sosofl/deploy/bootstrap/bootstrap_linux.sh`
- 发布失败可自动回滚：检查 `/var/backups/quant-sosofl/<timestamp>` 存在
- supervisor 在 systemd 下运行：`systemctl status quant-sosofl-supervisor.service`
- 定时任务存在：`systemctl list-timers --all | grep quant-sosofl`

## D. “真相文件”是否持续更新

在 `OUTPUT_DIR`（或 `reports/` 软链）检查最近更新时间：

- `healthcheck.json`
- `live_pnl_snapshot.jsonl`
- `reconciliation_report.jsonl`
- `executor_events.jsonl`
- `alerts.jsonl`
- `daily_status.json` + `daily_status_simple.md`

## E. 收益解释闭环（归因 + 成本偏差）

- income 明细在滚动写入：`income_events.jsonl`（同时有 `income_cursor.json`）
- 日归因存在：`daily_attribution.json`
- 成本偏差存在：`cost_assumptions.json` + `cost_deviation_report.json`
- `daily_status.json` 中能看到 `attribution` 与 `cost_deviation_report`

## F. 门禁与放量前自证（建议最小组合）

- 分钟级自证：`python tools/production_gate.py --profile smoke`
- Soak 起点记录：`python tools/m6_soak_start.py`
- 小时级候选发布前：按 `configs/m6_acceptance_2h.json` 长跑并 `production_gate`
- 盈利门（M14）可选扩展：
  - `configs/m14_acceptance.json` 设定归因覆盖率/费用偏差/滑点偏差阈值

## G. 现场止血（必须演练一次）

- 暂停开仓：`python tools/ops_pause.py on`
- 恢复开仓：`python tools/ops_pause.py off`
- 强制清仓（谨慎且强制确认）：`python tools/flatten_all_positions.py --yes`（需要 `CONFIRM_FLATTEN=YES`）

## H. 建议做一次“交接演练”

让接手同学独立完成：

1) 用 bootstrap 发布一次（允许无代码变更）并看懂回滚目录
2) 跑 `production_gate --profile smoke`
3) 生成一次 `daily_status` 并解释 `daily_attribution` 与 `cost_deviation_report`
4) 演练一次 `ops_pause on/off`，确认系统能回到 NORMAL

## I. Phase E 专项验收（交接最容易断的地方）

### I.1 唯一裁判与证据链

- OUTPUT_DIR 指向 Phase E 当前目录：`/var/lib/quant-sosofl/phase_e_current`
- `decision_bundle.json` 存在且可解释：`decision/action/reasons/suggested_actions/refs`
- `pipeline_report.json` 与 `pipeline_events.jsonl` 持续更新（可审计）

### I.2 关键门禁证据

- production gate 报告可追溯：`acceptance_runs/<run_id>/production_gate_report.json`
- daily gate 资格证据可追溯：`daily_reports/daily_summary_YYYYMMDD.json`，且能解释 `a_to_b_gate_ok`
- A→B gate 报告存在：`m17_a_to_b_gate_report.json`（或 daily_reports 内对应副本）

### I.3 自动化升档/回档兜底

- 自动升档 state 有留痕：`phase_e_auto_upgrade_state.json`（能解释“为什么没升/升到哪”）
- 自动回档 state 有留痕（若启用）：`phase_e_auto_rollback_state.json`
- 任何“不升档”的最终解释能落到 `decision_bundle.json`（禁止口头对账）

### I.4 回滚剧本（必须可执行）

- 止血：`python -m tools.ops_pause on`（只暂停开仓）
- 恢复：`python -m tools.ops_pause off`
- 如发生 only-reduce/halt 抖动：先止血，再按 `alerts.jsonl` 与 `risk_events.jsonl` 定位根因
