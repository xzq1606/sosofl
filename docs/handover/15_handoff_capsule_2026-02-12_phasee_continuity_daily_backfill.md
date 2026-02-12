# 交接胶囊（2026-02-12：Phase E continuity 门禁 + 日报缺口治理）

## GPT-5.2 快速上手（先跑这 2 条）
- 1) 一键值守（text）：`python -m tools.oneclick_bundle --output-dir "$OUTPUT_DIR" --format text --timeout-sec 60`
- 2) 连续性体检（只读）：`python -m tools.phase_e_continuity_check --output-dir "$OUTPUT_DIR" --window-minutes 180 --max-gate-age-sec 3600 --max-events-age-sec 900`

若看到 `daily_summary_missing_days` 或 `daily_summary_stub_days`：
- 先执行 oneclick 的 `NEXT`（会提示 `daily_reports_backfill --mode report/stub/reconstruct`）

## 本次目标：
- 解决 TESTNET 下 income 数据不可靠导致的升级误判：TESTNET 不把收益断流作为升级阻断信号；主网/Canary 才硬化为门禁。
- 治理 `daily_reports/daily_summary_YYYYMMDD.json` 历史缺口：把“缺失/补齐/不可重建”的口径固化成工具 + 提示 + 证据链。
- 让值守只看 oneclick 的 `NEXT` 就能走到正确的处置命令（先 report 再 stub/reconstruct）。

## 现状诊断（确认了哪些事实）：
- daily_summary 产物生成入口唯一在 `tools/directional_daily_gate.py`，由 `quant-sosofl-phasee-daily-gate.timer` 定时生成；历史窗口 `20260114-20260124` 的缺口更符合“当时没有启用/没有输入产物落盘”，不是当前链路故障。
- TESTNET 的 income cursor 会长期不动（或天然缺失），如果把它当硬门禁会导致误阻断升级判断。
- continuity check 读取超大的 `executor_events.jsonl` 在服务器上存在被 OOM kill 的风险，需改为尾部读取。

## 我做了什么（关键文件/入口）：
- Phase E pipeline 侧：
  - `tools/phase_e_pipeline_controller.py`：新增 continuity gate，写入 `pipeline_report` + `decision_bundle.signals.continuity`，并确保每次运行都会落盘 `phase_e_continuity_report.json`。
  - `configs/phase_e_pipeline_policy.json`：按 stage 配置 continuity：
    - TESTNET：`enforce=false` 且 `income_stale_cap_sec=365d`
    - LIVE：`enforce=true` 且 `income_stale_cap_sec=12h`（income_cursor_missing/stale 触发 `continuity_no_go`）
- continuity 体检侧：
  - `tools/phase_e_continuity_check.py`：
    - 增加 `income_cursor_missing` 检测与参数化 `income_stale_cap_sec`
    - 增加 `daily_summary_stub_days`（识别 backfill stub，防止伪连续）
    - suggested_actions 细化为：report / stub / reconstruct 三类动作
    - `executor_events.jsonl` 尾部读取（避免 OOM）
- 日报缺口治理工具：
  - `tools/daily_reports_backfill.py`：支持 `--mode report/stub/reconstruct`
    - report：扫描每一天“证据是否齐全”并给出 `reconstructable`
    - stub：对缺失日生成 stub（显式标注 `backfill.kind=stub`）
    - reconstruct：仅当 `reconstructable=true` 才写入 `backfill.kind=reconstructed` 的日报（不会瞎编）
  - `tools/m16_phase_e_upgrade_gate.py`：稳定性检查将 `backfill.kind=stub` 视为缺失日，避免用 stub 伪造连续达标。
- oneclick 值守侧：
  - `tools/oneclick_bundle.py`：当 continuity 出现日报缺口类问题（missing/stub）时，`NEXT` 优先提示 `daily_reports_backfill` 命令（而不是 continue soak）。

## 我没做什么（刻意不碰的范围）：
- 没有把 stub 当作“真实日报”去参与任何升档/放量判断；stub 明确只用于审计与连续性展示。
- 没有尝试伪造缺失窗口的真实 gate 结论；report 扫描确认不可重建就保持 stub + WARN。
- 没有修改策略/alpha 逻辑，仅改门禁、证据链、值守提示与 backfill 工具。

## 验证（跑了什么/看了哪些产物路径）：
- 本地回归：
  - `pytest` 覆盖：continuity 新 issue/suggested_actions、daily_reports_backfill report/reconstruct、m16 忽略 stub、oneclick NEXT 覆盖逻辑。
  - `mkdocs build` 与 docs_sync_check 通过。
- 服务器验证（OUTPUT_DIR=`/var/lib/quant-sosofl/phase_e_current`）：
  - backfill stub：对 `20260114-20260124` 生成 stub，continuity 从 `daily_summary_missing_days` 变为 `daily_summary_stub_days`。
  - backfill report：对上述窗口扫描结果 `reconstructable=0`，确认不可真实重建。
  - oneclick_bundle：`NEXT` 自动提示执行 `daily_reports_backfill --mode report`。

## 结论（READY/HOLD/GO/NO-GO 等）：
- TESTNET：income 断流不再导致升级误判；continuity 仍会提示日报 stub（WARN）以便审计。
- 日报缺口：该历史窗口不可真实重建，按规范保留 stub + WARN，避免伪连续。

## 证据三元组（路径 + ts_ms + gate report）：
- 结论文件：`/var/lib/quant-sosofl/phase_e_current/decision_bundle.json`
- ts_ms：`1770902955031`
- gate report：`/var/lib/quant-sosofl/phase_e_current/acceptance_runs/20260212_132422_afb53305/production_gate_report.json`

补充证据：
- continuity report：`/var/lib/quant-sosofl/phase_e_current/phase_e_continuity_report.json`（issues 包含 `daily_summary_stub_days`）
- daily_reports backfill：`/opt/quant-sosofl/tools/daily_reports_backfill.py`
- oneclick NEXT：`/opt/quant-sosofl/tools/oneclick_bundle.py`

## 风险与回滚（撤销步骤与影响范围）：
- 风险：如果把 continuity 的日报 stub 当成真实日报，可能误导“稳定性连续天数”类判断；已在 m16 中把 stub 当缺失日规避。
- 回滚：
  - 若需恢复旧行为：撤回 `oneclick_bundle` 的 NEXT override 与 continuity suggested_actions 细化即可；不影响交易执行。
  - 若需取消日报 stub：删除 `daily_reports/daily_summary_YYYYMMDD.json` 中 `backfill.kind=stub` 对应文件即可（连续性会恢复为 missing_days WARN）。

## 下一步（按优先级 1-3 条）：
1) 若未来出现 `daily_summary_missing_days`：先跑 `daily_reports_backfill --mode report` 判断是否可 reconstruct，再决定 stub 或修 timer。
2) 若主网阶段准备硬化 income：确认 income_cursor/ income_events 的推进策略与数据源可靠性，再调整 `income_stale_cap_sec` 与 enforce_on_testnet。
3) 把 backfill 的命令模板加入 ops_runbook（值守手册）与交接会议包的“常用命令清单”。
