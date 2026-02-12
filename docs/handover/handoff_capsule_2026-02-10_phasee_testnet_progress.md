## 本次目标

- 修复发布链路不稳定（.venv 软链环路/缺失导致回滚与 systemd 反复退出），恢复 testnet 可持续运行
- 解卡 `pause_entries=true`（ops_pause）导致的“只能等”的假死状态，让系统回到可持续产样本
- 固化 testnet 数据归档与未来主网隔离的可执行路径

## 现状诊断（确认了哪些事实）

- 当前运行环境为 Binance TESTNET：`decision_bundle.stage=TESTNET`
- 当前系统处于可运行状态：`pause_entries=false`，`decision_bundle decision=GO action=CONTINUE`，`production_gate ok=true`
- 当前不建议升档：`oneclick_bundle action=DO_NOT_UPGRADE`（原因是升档门槛样本不足/研究门禁失败等，不阻断继续跑）

## 我做了什么（关键文件/入口）

- 发布链路修复
  - 修复 Linux 部署脚本对 `.venv/secrets` 复用软链的环路风险，并保证部署后 `/opt/quant-sosofl/.venv/bin/python` 存在：[deploy_release_linux.sh](file:///e:/quant-sosofl/scripts/release/deploy_release_linux.sh)
  - 修复 Windows 一键发布脚本在 `.venv` 不存在时仍强制取证导致误报失败：[deploy_release_windows.ps1](file:///e:/quant-sosofl/scripts/release/deploy_release_windows.ps1)
  - 已发布并生效（server current）：`release_id=sync_20260210_221348`
- testnet 噪声治理
  - `tools/research_stat_gate_report.py` 在 stage=TESTNET 时将“样本不足/缺 trials”的情形降级为 WARN（不再作为 FAIL 建议 HOLD_UPGRADE）。
  - `tools/oneclick_resume.py` 将 `-2011 Unknown order sent`（cancel 类幂等失败）视为可忽略的 BINANCE_CALL_FAILED，避免误阻断恢复开仓。
- 解卡（恢复开仓）
  - 执行了 `oneclick_resume --apply` 把 `pause_entries` 从 true 切为 false（落盘 `ops_state.json`）
  - 手工触发 `pipeline-controller` 与 `auto-conclude` 刷新裁判输出，使结论与状态对齐
- 数据归档/隔离
  - 新增 testnet OUTPUT_DIR 归档/隔离工具（默认 dry-run，`--apply` 才会移动目录）：[phase_e_archive_output_dir.py](file:///e:/quant-sosofl/tools/phase_e_archive_output_dir.py)
  - 在 testnet runbook 增加归档与主网隔离章节（停止写入→dry-run→apply→切主网新 OUTPUT_DIR→恢复服务）：[phase_e_testnet_runbook.md](file:///e:/quant-sosofl/docs/phase_e_testnet_runbook.md)

## 我没做什么（刻意不碰的范围）

- 没有启用主网（mainnet）交易，也没有做任何“主网盈利判断”
- 没有对策略本身做结构性改造；当前目标仅是“testnet 可持续运行并产样本”
- 没有删除历史 testnet 数据，只提供了“先归档隔离、后按保留期清理”的路径

## 验证（跑了什么/看了哪些产物路径）

- 本地回归：`pytest 333 passed`
- 服务器侧裁判：读取 `oneclick_bundle`（OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current）确认：
  - `pause_entries=false`
  - `production_gate ok=true`
  - `decision_bundle decision=GO action=CONTINUE stage=TESTNET`

## 结论（READY/HOLD/GO/NO-GO 等）

- 运行结论：GO（允许继续跑 testnet 产样本）
- 升档结论：DO_NOT_UPGRADE（继续累积样本与稳定性证据，暂不升档）

## 证据三元组（路径 + ts_ms + gate report）

- conclude：`/var/lib/quant-sosofl/phase_e_current/daily_reports/phase_e_auto_conclude_latest.json`，`ts_ms=1770732989395`
- decision_bundle：`/var/lib/quant-sosofl/phase_e_current/decision_bundle.json`，`ts_ms=1770732987545`
- production_gate_report：`/var/lib/quant-sosofl/phase_e_current/acceptance_runs/20260210_141451_bfde5d8f/production_gate_report.json`，`ts_ms=1770732891281`

## 当前问题与“后续等多久”

- 不需要等待才能运行：当前 `pause_entries=false` 且系统已处于可运行状态
- 如果目标是“升档/更强门禁通过”，需要等待样本数达到门槛（例如 `exec_samples` 从 2 增至 >=20），以及研究门禁产物补齐（`research_stat n_trials` 不为 0）

## 风险与回滚（撤销步骤与影响范围）

- 若再次出现部署后 `/opt/quant-sosofl/.venv/bin/python` 缺失或 ELOOP：
  - 优先回滚到上一版 release（/opt/quant-sosofl_prev_* 指针）并重新发布
- 若出现 `pause_entries=true`：
  - 先用 `oneclick_bundle` 查明 blockers 与探针/门禁是否通过，再决定是否执行 `oneclick_resume --apply`

## 下一步（按优先级 1-3 条）

1. 继续在 testnet 运行产样本（目标：exec_samples>=20，减少 ONLY_REDUCE 触发频率）
2. 补齐 research_stat 所需产物链路（让 `n_trials>0`，避免研究门禁“永远 fail”）
3. testnet 跑通后执行 OUTPUT_DIR 归档隔离，并为 mainnet 使用新的 OUTPUT_DIR（避免口径混用）
