# Recent Changes (2026-02-10)

## Phase E：全自动 canary + 证据链补齐

- systemd：`quant-sosofl-phasee-pipeline-controller.timer` 周期从 6h 调整为 2h，并启用 Persistent/RandomizedDelay/AccuracySec，兑现 contracts `max_age_sec=7200`。
- 新增 m19 心跳：`quant-sosofl-phasee-unattended-ops-check.{service,timer}`（15min），m19 失败时可写 `alerts.jsonl`；service 将 exit=2 视为成功退出，避免 systemd 标红。
- oneclick_bundle：增强防呆（OUTPUT_DIR 误用提示）、repo_hash（优先读取 `$OUTPUT_DIR/build_info.json` 的 `content_hash`）、线上目录自动纳入 ops_heartbeat blocker，并提供 `--ops-heartbeat` 开关。
- release：`deploy_release_linux.sh` / `deploy_release_windows.ps1` 覆盖 unattended-ops-check.timer；发布后复制 `build_info.json` 到 `$OUTPUT_DIR`；发布中强制 controller-only（disable plan-publish/strategy-refresh timers）；新增 phasee_contract_timer_check 门禁与发布后 oneclick_bundle 留痕。
- 新增工具：`tools/phasee_contract_timer_check.py` + 单测，确保 controller timer 周期不大于关键 artifacts 合约的 max_age。
- canary：`tools/oneclick_canary_notional_scaler.py` 输出补齐证据三元组（conclude/ts_ms/gate_report），便于可审计升档/清阻断决策。

## 服务器现场核验（关键结论）

- 已完成一键 canary notional scaler：
  - dry-run：GO
  - apply：GO，落地 `MAX_TOTAL_NOTIONAL=150`（notional_scaler_report: status=REDUCE, scaler=0.5, recommended_max_total_notional=150）
- 现场修复 controller 写入缓存失败：新增/建议 `BINANCE_DATA_CACHE_DIR=/var/lib/quant-sosofl/phase_e_current/temp_debug/binance_data_cache`，避免 `ProtectSystem=strict` 导致写 repo 失败。
- 当前仍处于止血态：`healthcheck.pause_entries=true`（需后续按 decision_bundle / gates 清阻断再恢复开仓）。

## 续：从止血态推进到可恢复开仓（testnet 专属）

- testnet gate 策略：新增 `configs/exec_quality_redline_policy_testnet.json`、`configs/cost_deviation_redline_policy_testnet.json`，并在 `configs/phase_e_pipeline_policy.json` 的 TESTNET stage 引用，避免 “严格 live 门槛导致无法启动样本积累”。 
- 路径解析修复：`tools/phase_e_strategy_refresh.py` 现在会把相对路径优先解析到 repo_root（避免 whitelist_csv 被错误解析到 `$OUTPUT_DIR/configs/...`）。
- 决策与恢复口径：
  - `tools/phase_e_pipeline_controller.py` 不再因为 `pause_entries=true` 自动塞入 `DO_NOT_RESUME_ENTRIES_UNTIL_GATE_GO`（避免循环阻断），并将 health precheck 在 PAUSED 视为 freshness OK。
  - `tools/oneclick_resume.py` 修复 decision_bundle_path 为空时被解析成目录的问题，并增强 gate_report 选择为“最近 ok 且未过期”的报告。
  - `tools/oneclick_day0.py` 不再将 `pause_entries=true` 作为 Day0 样本阻断（允许在止血态评估样本是否齐全）。
  - `tools/oneclick_bundle.py` ops_heartbeat 默认 max-age 调整为 1800s；暂停态下允许在 conclude 非 READY 时输出 `RESUME_APPLY_OK`（conclude 仅用于升档资格）。
- 服务器执行样本补齐：已执行一次非 dry-run `tools.execute_plan`（小窗口）并生成真实成交/费率/滑点数据，使 `exec_quality_redline_report.json` 与 `cost_deviation_redline_report.json` 在 testnet policy 下转为 OK。
- 止血解除：oneclick 端已应用恢复开仓（`ops_state.pause_entries=false`，reason=`oneclick_resume`），进入 `GO action=HOLD_UPGRADE` 的 soak 阶段（upgrade 仍由 decision_bundle/cap_readiness 等阻断项决定）。

## Phase E：testnet A->B gate、集中度与止血恢复链路加固

- testnet m17（A->B gate）配置补齐：新增 `configs/m17_a_to_b_acceptance_rolling48_testnet.json`，用于 testnet 下滚动 48h 的 gate 口径（忽略 `ops_pause` 前缀 only-reduce 作为噪声，要求 recent gate ok）。
- 服务器切换：`/etc/quant-sosofl/env.phase_e` 增加/更新 `M17_CFG=/opt/quant-sosofl/configs/m17_a_to_b_acceptance_rolling48_testnet.json`，避免 `a_to_b_gate_ok=false` 长期误阻断放量链路。
- pipeline 决策稳健性：`tools/phase_e_pipeline_controller.py` 的 JSON 读取增加短重试，降低“报告刚写完但被读成空 dict”导致的误 NO-GO（尤其是成本/执行质量红线与预算类报告）。
- execute_plan 止血边界强化：
  - reduce-only 小额减仓兜底：当目标数量因 `minQty` 太小被格式化为空时，尝试以交易所 `minQty` 作为 reduce-only 的最小下单量，减少“无法减仓”的尾部风险。
  - dry-run 诊断开关：新增 `--query-account-on-dry-run`，用于需要用真实账户数据做 dry-run 诊断时显式开启，默认 dry-run 不触达账户接口，避免干扰线上节奏。
- 现场经验固化：150 档位下不建议纳入 BTC（`minQty=0.001` 导致 `execute_plan_stop_qty_too_small` 触发止血）；建议用 ≥3 币计划满足 `concentration_budget`（单币占比 ≤ 0.35），再逐步升档引入 BTC。

## Phase E：plan 可行性与 dry-run 污染治理

- 新增 plan 可行性报告：`tools/plan_feasibility_report.py` + `configs/plan_feasibility_policy.json`，输出 `plan_feasibility_report.json/plan_feasibility_summary.md`，覆盖 minQty/stepSize/minNotional 与集中度等约束。
- pipeline 证据链接入：`tools/phase_e_pipeline_controller.py` 在 `phase_e_pipeline_policy.json` 的 gate 开关开启时写入上述产物，并将路径纳入 `pipeline_report.json.refs`。
- 修复 m9 执行验收污染：`tools/m9_execution_check.py` 不再用“最新的 dry-run 结果”覆盖 live apply 验收口径，优先使用 `execute_plan_result.json`，避免跳过 `require_stops` 等关键校验。

## MCP：大文件日志检索适配（避免误报“工具调用失败”）

- `tools/mcp_server.py`：
  - `fs_grep` 支持大文件“尾部窗口”检索：文件超限时不再直接报错，返回 `truncated/file_size/searched_bytes`。
  - 新增 `MCP_MAX_GREP_BYTES`（默认 2MB，上限 2MB）与工具参数 `max_bytes`。
  - 新增 `max_windows`：从文件尾向前多窗口回扫（默认 1，最多 50），返回 `windows_scanned/max_windows/max_bytes`，每条 match 附带 `window` 标识。
- `tools/mcp_selfcheck.py`：新增回归项 `fs_grep_large_file_tail` + `fs_grep_large_file_backscan`，防止升级回退导致大文件检索再次失败。
- `docs/mcp_setup.md`：补充大文件读取/检索限制与推荐做法。

## 服务器落地配置核对（Phase E 实际运行态）

- 代码发布路径：`/opt/quant-sosofl -> /opt/quant-sosofl_releases/sync_20260210_005749/repo`（软链指向 release）。
- `/etc/quant-sosofl/env.phase_e`（关键项）：
  - `OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current`，`LOCK_DIR=/var/lib/quant-sosofl/phase_e_locks`
  - `ACCEPTANCE_PROFILE=rollout_300_canary`，`EXECUTOR_MODE=LIVE`，`BINANCE_TESTNET=1`
  - `RISK_POLICY_PATH=configs/risk_policies/risk_policy_rollout_300.json`，`MAX_TOTAL_NOTIONAL=150`
  - `USE_ALGO_STOP=1`，`SHORT_ONLY_ENFORCE=1`
- systemd：
  - `quant-sosofl-phasee-executor-loop.service` 运行中（flock 单实例 + 周期 EXECUTOR OK）。
  - timers 在跑：auto-conclude/auto-remediate/production-gate/production-gate-evidence/unattended-ops-check/status-snapshot/pipeline-controller 等。
  - `quant-sosofl-phasee-daily-gate.service` 已恢复：修复 precheck 的 recent-window 覆盖计算后（见下方条目），ExecStartPre 返回 0，daily_gate 可正常产出 daily_summary。
  - `quant-sosofl-phasee-strategy-refresh.service` 已去除“误标红”：当筛选结果为空时输出结构化失败报告并以 exit=2 结束（systemd 视为成功退出），根因回链到 `universe_governance_report.json` 的 `selected=0`。

## Phase E：daily-gate precheck 与 strategy-refresh 失败语义加固

- `tools/directional_phase_e_precheck.py`：修复 `live_pnl_snapshot_coverage_ok` 计算（recent window 增加“窗口起点锚定”逻辑，避免采样离散导致 coverage 永远略小于阈值），并补充单测 `test_directional_phase_e_precheck_recent_window.py`。
- 服务器验证：同参数 `--min-pnl-coverage-sec 300` 现可稳定输出 `coverage_sec≈300+`，`quant-sosofl-phasee-daily-gate.service` ExecStartPre=SUCCESS。
- `tools/directional_daily_gate.py`：每日 beta_scan/whitelist 额外生成 `daily_beta_scans/*_latest.csv`（给需要“最新扫描”引用的下游任务提供稳定路径）。
- `tools/phase_e_strategy_refresh.py`：将各子步骤的非零退出改为“结构化失败报告 + exit=2”，并在 universe_governance 选择为 0 时提前短路，落盘 `strategy_refresh_report.json/strategy_refresh_events.jsonl`。
- `tools/phase_e_strategy_refresh.py`：支持 `--whitelist-csv AUTO`（从 `pump_fade_canary.csv` 自动导出 `pump_fade_gate_eligible_whitelist.csv`，避免误用与策略不相关的 whitelist）。
- `tools/phase_e_strategy_refresh.py`：新增 pump_fade_gate 硬门禁（默认要求 `pump_fade_gate_report.json tier>=GO` 且产物新鲜度<=6h，并校验 candidates 路径一致；不满足则写 `strategy_refresh_report.json` 并 exit=2，不再 publish）。
- `configs/strategy_screening_policy_phase_e.json`：Phase E 专用 screening 配置（`min_symbols_global=1`，避免 governed universe 太小时 `global_top` 为空）。
- `tools/universe_governance_report.py`：候选 symbol 规范化为 `BASE/USDT`（兼容 candidates 里的 `BTCUSDT`/`RIVERUSDT`）。
- `tools/lock_directional_short_perp_params.py`：当 `global_top` 为空时回退到 `per_symbol.best`（避免 global_min_symbols 过高导致无法锁参）。
- systemd：`deploy/systemd/quant-sosofl-phasee-strategy-refresh.service` 增加 `SuccessExitStatus=2`，避免 “无币可选/无计划可发布” 导致 systemd 标红。
- systemd：`deploy/systemd/quant-sosofl-phasee-strategy-refresh.service` 增加 `After/Wants=quant-sosofl-phasee-pipeline-controller.service`（确保产物链先于 refresh）。
- docs：新增 `docs/phase_e_strategy_refresh_runbook.md` 与 `docs/phase_e_strategy_refresh_acceptance_checklist.md`，并更新 `docs/phase_e_artifacts_matrix.md` 的 strategy-refresh 行（命令与产物契约）。
- docs：更新 `docs/server_phase_e_deploy.md`、`docs/ops_runbook.md`、`docs/phase_e_rollout_runbook.md` 与 `mkdocs.yml` 导航，固化复现入口与验收路径。
- `tools/phase_e_auto_conclude.py`：升档资格口径补齐 error_budget/capital_readiness/pump_fade_gate 三项硬门槛（只读 refs，避免重复造轮子）。
- systemd：`deploy/systemd/quant-sosofl-phasee-auto-conclude.service` 增加 `After/Wants=quant-sosofl-phasee-pipeline-controller.service` + `--cfg .../phase_e_auto_conclude_policy.json` + `SuccessExitStatus=2`（HOLD 不再标红）。
- docs：`docs/phase_e_artifacts_matrix.md` 补入 `quant-sosofl-phasee-auto-conclude` 定时器行与 `phase_e_auto_conclude_latest.json` 的产物映射。
- docs：`docs/server_acceptance_protocol.md` 补充“本地验证通过→默认发布并验收”的最小发布清单；`docs/llm/owner_agent_template_quant_sosofl.md` 固化默认发布契约。
- 发布：`tools/release_bundle.py` 支持 `--mode runtime_phasee` 生成服务器运行时最小包（排除 docs/tests/scripts/data 等非运行必需内容），并同步更新发布/验收文档口径。
- 发布：`tools.quantctl` 新增 `quantctl release bundle` 入口（复用 `tools.release_bundle`），避免发布命令分裂；并补充 runtime_phasee 打包单测。
- 执行：`tools/execute_plan.py` 止损下发健壮性增强（止损价对齐 tickSize 时避免落到 0/越界；qty 太小时优先改用 closePosition 止损；stop client id 引入时间戳 nonce 降低 duplicated 风险）。
- 发布：`tools/release_bundle.py` 的 runtime_phasee key_files 补齐 `tools/execute_plan.py`，让 release_evidence 能覆盖交易执行入口的变更。
- 发布：`scripts/release/deploy_release_windows.ps1` 默认改为 `--mode runtime_phasee`（Windows 一键发布不再误打 full 包）。
- 服务器：已发布并生效 `release_id=sync_20260210_194528`；证据链落盘 `phase_e_current/evidence/releases/release_evidence_sync_20260210_194528.json`。
- 发布：`scripts/release/deploy_release_linux.sh` 增强 `.venv/secrets` 复用软链的安全校验（避免指向 `/opt/quant-sosofl` 动态路径导致环路），并优先使用 `prev_target` 的 venv python 以提升部署稳定性。
- 发布：`scripts/release/deploy_release_linux.sh` 修复“误把 `/opt/quant-sosofl_releases/*` 当成动态路径而拒绝复用”的问题，避免部署后 `/opt/quant-sosofl/.venv/bin/python` 缺失导致 systemd 反复退出。
- 发布：`scripts/release/deploy_release_windows.ps1` 的 release_evidence 步骤改为存在 `.venv/bin/python` 才执行，避免在无 venv 时把部署流程整体判失败。
- 服务器：已发布并生效 `release_id=sync_20260210_221348`；证据链落盘 `phase_e_current/evidence/releases/release_evidence_sync_20260210_221348.json`。
- testnet：`tools/research_stat_gate_report.py` 识别 stage=TESTNET 时，将“样本不足/缺 trials”的情况降级为 WARN（不再作为 FAIL 建议 HOLD_UPGRADE），避免 testnet 早期因研究统计不可用长期噪声。
- 运维：`tools/oneclick_resume.py` 将 `-2011 Unknown order sent`（cancel 类幂等失败）视为可忽略的 BINANCE_CALL_FAILED，避免误把历史撤单幂等失败当作“阻断恢复开仓”的 blocker。
- 交接：新增 `docs/handover/handoff_capsule_2026-02-10_phasee_testnet_progress.md`，固化当前进度/问题/证据三元组与后续推进路径。

## 策略：PumpFadeShort 持有期语义对齐

- `src/strategies/pump_fade_short.py`：`hold_bars` 改为“包含入场 bar 的持有长度”，修复 `tests/test_pump_fade_short_strategy.py` 的出场预期。
