# 运维一键工具（server-side）

目标：把“看状态 / 看结论 / 判断能否恢复开仓 / 执行恢复开仓”收敛成固定入口，避免受本机命令行/沙箱/引号影响，且每次输出都带最小证据三元组（路径 + ts_ms + gate report）。

适用场景：

- 交接期：接手人不需要懂代码，只需要看一行结论与证据
- 线上排障：优先确认是否在止血（pause_entries）与 gate 是否连续 GO
- 无人值守：把“能否解除止血”变成机器可判定、可审计的流程

## 工具清单

以下脚本建议在服务器上运行（路径固定、工作目录固定、输出稳定）：

- 状态一行（只读）：`/opt/quant-sosofl/tools/oneclick_status.py`
- 结论一行 + 证据三元组（只读）：`/opt/quant-sosofl/tools/oneclick_conclude.py`
- 解除止血准入判定（默认只读，带 `--apply` 才执行）：`/opt/quant-sosofl/tools/oneclick_resume.py`
- 汇总一键（A：极简+建议）：`/opt/quant-sosofl/tools/oneclick_bundle.py`
- 执行一键（可控 apply）：`/opt/quant-sosofl/tools/oneclick_execute.py`
- Day0 验收（只读）：`/opt/quant-sosofl/tools/oneclick_day0.py`
- Stop/条件单链路验收（只读）：`/opt/quant-sosofl/tools/oneclick_stop.py`

## MCP（只读）快捷入口

如果你通过 Trae 的 MCP 连接到服务器，可以直接调用 MCP 内置只读工具拿到同样的 JSON 结论（不需要写 ssh 命令）：

- `oneclick_status`
- `oneclick_conclude`
- `oneclick_resume_check`
- `oneclick_bundle`

## 推荐用法（Phase E）

### 1) 看当前是否止血、gate 是否在过

```bash
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/oneclick_status.py --output-dir /var/lib/quant-sosofl/phase_e_current
```

输出形态：

- 第一行：`mode=... pause_entries=... conclude=... gate_ok=...`
- 第二行：`EVIDENCE health=... ts_ms=... conclude=... ts_ms=... gate_report=... ts_ms=...`
- 额外行（可选）：若存在 `capital_readiness_report.json` 且窗口内出现 internal only-reduce，将输出 `CAPITAL_READINESS decision=... unlock_in_min=...`（用于判断“等窗口滚动”还是“必须修复”）

### 2) 只看每日结论（READY/HOLD）

```bash
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/oneclick_conclude.py --output-dir /var/lib/quant-sosofl/phase_e_current
```

输出形态：

- 第一行：`HOLD_UPGRADE` / `READY_UPGRADE` / `INSUFFICIENT_DATA` 等
- 第二行：证据三元组

### 2.1) 一次拿齐（推荐贴群/交接）

```bash
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/oneclick_bundle.py --output-dir /var/lib/quant-sosofl/phase_e_current
```

### 2.1.1) 交接自检（推荐交接给下一个 Trae GPT-5.2）

```bash
/opt/quant-sosofl/.venv/bin/python -m tools.handover_check --output-dir /var/lib/quant-sosofl/phase_e_current --pretty
```

说明：

- 输出 JSON 报告，默认会包含 oneclick_bundle 的结论/证据/next（结构化），用于“只读一键交接”
- 如需跳过 oneclick（极端环境）：加 `--no-oneclick`

说明：

- 一次输出：status + conclude + resume_check + day0 + stop，并给出自动 GO/NO-GO 与下一步动作
- 如果 `OUTPUT_DIR/decision_bundle.json` 存在，bundle 会把它作为“裁判口径”纳入输出（text 首行展示 decision/action；json 返回 decision_bundle 字段）
- 如果 `capital_readiness_report.json` 显示 `decision=BLOCK` 且能计算解锁倒计时，bundle 会把 `capital_readiness:BLOCK` 与 `unlock_in_min=...` 纳入 blockers（用于值守判断等待/修复优先级）。
- 如果 `pause_entries=true` 且 `ops_pause_reason=connectivity_failed`，bundle 会尝试从 `executor_events.jsonl` 的最新 `BINANCE_CONNECTIVITY/BINANCE_PRIVATE_PROBE` 里提取失败 probe 与错误分类，纳入 blockers（例如 `connectivity:fail:time:NETWORK`），便于快速定位“网络/时间戳/限频/权限”方向。
- bundle 的 JSON 输出会附带 `internal_only_reduce_24h`（从 `risk_events.jsonl` 汇总近 24h internal only-reduce 的关键子串计数 + latest_ts），用于快速确认 “internal 是否还在增长”。
- run_executor 写入的 `risk_events.jsonl` 新增 `reason_code/reason_detail` 后，bundle 的 internal24h 汇总会优先使用 `reason_code`（更稳、更少依赖子串）。
- 如果 decision_bundle 含 `HOLD_UPGRADE/DO_NOT_UPGRADE`，bundle 会把 action 置为 `HOLD_UPGRADE/DO_NOT_UPGRADE`，避免误导为 `UPGRADE_OK`

## oneclick_snapshot（只读快照留痕）

- 作用：把当前 `oneclick_status + oneclick_bundle(json) + capital_readiness_report.json` 固化到 `$OUTPUT_DIR/snapshots/<ts_ms>/`，用于值守记录对比“internal 是否真的没再增长”
- 用法：`python -m tools.oneclick_snapshot --output-dir "$OUTPUT_DIR" [--tag <name>]`

## oneclick_snapshot_diff（只读快照对比）

- 作用：对比 snapshots 的两份快照（默认取最新两份），输出 internal 24h 增量、pause_entries 变化、capital_readiness 的 decision/unlock 变化。
- 用法：`python /opt/quant-sosofl/tools/oneclick_snapshot_diff.py --output-dir "$OUTPUT_DIR"`（或指定 `--a/--b`）
- 如果 `OUTPUT_DIR/reconciliation_report.jsonl` 存在，bundle 会展示 `recon_ok`（并在第二行 evidence 输出 `recon_report=...`；json 返回 reconciliation_last）
- 如果 output-dir 缺少 `healthcheck/executor_events/live_pnl_snapshot` 等关键运行态产物，但系统在 `/var/lib/quant-sosofl/phase_e_current` 正常产物，bundle 会提示 `output_dir_misuse:suggest=...`，避免“用错目录导致假 NO_GO”。 
- 在 `/var/lib/quant-sosofl/phase_e_current` 下，bundle 会自动纳入 `m19_unattended_ops_check` 的心跳判定（自愈器/告警器 state 是否新鲜）；失败会以 `ops_heartbeat:*` blocker 形式呈现（可用 `--ops-heartbeat` 强制开启或关闭）。
- bundle 会优先从 `$OUTPUT_DIR/build_info.json` 读取 `content_hash`；若设置 `EXPECTED_REPO_CONTENT_HASH`，会输出 `repo_hash_mismatch` blocker 用于识别“线上版本漂移”。 

## 输出格式（A：极简 + 建议）

建议在群内留痕/日报时使用固定格式：

- 结论：一行
- 证据三元组：一行
- 下一步动作：一行（固定 NEXT ...；只给建议，不自动 apply）

### 2.2) 一键执行（只在 action 明确且你显式 --apply 时执行）

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.oneclick_execute --output-dir "$OUTPUT_DIR"
/opt/quant-sosofl/.venv/bin/python -m tools.oneclick_execute --output-dir "$OUTPUT_DIR" --apply
```

说明：

- 默认不执行任何有副作用动作，只输出“是否可执行/下一步建议”
- `--apply` 才会按 `oneclick_bundle` 的 `action` 执行白名单动作（例如恢复开仓/升档），并写入 `alerts.jsonl` 留痕

### 3) 判断“现在是否允许解除止血”（不执行）

```bash
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/oneclick_resume.py --output-dir /var/lib/quant-sosofl/phase_e_current
```

输出形态：

- `RESUME_ALLOWED ...` 或 `RESUME_BLOCKED ...`
- `RESUME_BLOCKED` 时会打印 `BLOCKERS ...`，并附带最近一次失败事件（脱敏/截断后的摘要）

### 4) 执行解除止血（显式开关）

```bash
OPS_PAUSE_REASON=oneclick_resume /opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/oneclick_resume.py --output-dir /var/lib/quant-sosofl/phase_e_current --apply
```

说明：

- 只有在 `RESUME_ALLOWED` 时才会执行 `ops_pause off`
- 会在 `$OUTPUT_DIR/alerts.jsonl` 记录 `oneclick_resume_apply`（PASS/FAIL/SKIP）

## 使用 quantctl（更短、更统一）

如果你希望统一入口（本地/服务器都同一套命令），推荐使用 `tools/quantctl.py` 的 `oneclick` 子命令：

```bash
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/quantctl.py oneclick status --output-dir /var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/quantctl.py oneclick conclude --output-dir /var/lib/quant-sosofl/phase_e_current
OPS_PAUSE_REASON=oneclick_resume /opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/quantctl.py oneclick resume --output-dir /var/lib/quant-sosofl/phase_e_current --apply
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/quantctl.py oneclick bundle --output-dir /var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/quantctl.py oneclick day0 --output-dir /var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/quantctl.py oneclick stop --output-dir /var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/quantctl.py oneclick execute --output-dir /var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/quantctl.py oneclick execute --output-dir /var/lib/quant-sosofl/phase_e_current --apply
```

也可以使用 `phasee autopilot` 把“产出 decision_bundle（裁判）+ oneclick_execute（执行）”合并为一个命令：

```bash
OUT=/var/lib/quant-sosofl/phase_e_current
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/quantctl.py phasee autopilot --output-dir "$OUT"
/opt/quant-sosofl/.venv/bin/python /opt/quant-sosofl/tools/quantctl.py phasee autopilot --output-dir "$OUT" --apply
```

## 安全边界与判定逻辑

### oneclick_status / oneclick_conclude

- 只读：不修改任何系统状态
- 以 `healthcheck.json`、`phase_e_auto_conclude_latest.json`、`acceptance_state.json` 作为输入，输出“极简可审计结果”

### oneclick_resume

- 默认只读：只做“是否允许解除止血”的判定
- `--apply` 才执行：通过 `tools.ops_pause off` 写入 `ops_state.json` 解除 `pause_entries`
- `decision_bundle` 门控（默认启用）：若裁判为 `NO_GO/FREEZE` 或 `action!=CONTINUE` 或存在 `HOLD_UPGRADE/DO_NOT_UPGRADE` 等建议动作，将阻断 `--apply`
- 阈值与策略：默认读取 `configs/oneclick_resume_policy.json`（服务器：`/opt/quant-sosofl/configs/oneclick_resume_policy.json`），可用命令行参数覆盖
- 判定维度（满足才允许）：
  - `healthcheck` 足够新鲜且 `pause_entries=true`
  - `BINANCE_PRIVATE_PROBE` 近期为 OK（positions/open_orders 可读）
  - 近期无 `BINANCE_CONNECTIVITY ok=false`
  - 近期无“阻断型” `BINANCE_CALL_FAILED`
  - 默认要求最近一次 `production_gate` 在有效窗口内为 GO（可通过 `--no-require-gate` 关闭）

说明：`Order does not exist (-2013)` 的“查询类”报错在 testnet/只读查询场景较常见，默认不作为阻断型失败。

说明：`-4120` 属于“stop 端点不兼容”类问题；如果后续已经产生 `STOP_SENT/STOP_CONFIRMED/STOP_PRESENT` 的成功证据，则 stop 检查会以“最新证据”为准，不再被历史错误长期误拦。

说明：`--apply` 解除止血写入的是 `ops_state.json`；`healthcheck.json` 的 `pause_entries` 会在下一次 executor-loop 探针刷新后同步更新。若你在 apply 后立刻看到 `pause_entries=true`，优先等待 1 个 probe 周期再复查 `oneclick_status`。

常见误解：
- `ops_pause_reason=execute_plan_stop_qty_too_small:<SYMBOL>` 不等价于 “gate 失败”，通常是 execution plan 在当前资金档位无法满足交易所 `minQty`，导致 stop 覆盖无法成立从而主动止血。此时不应反复解封，应先调整 plan（例如小资金阶段不纳入 BTC）并复跑 `oneclick_stop`。
- 手工跑 `tools.execute_plan` 修 stop 链路时，如果没有加载 `/etc/quant-sosofl/env.phase_e`，`EXECUTOR_MODE` 可能默认为 `dry_run`，导致“看似执行但未落地”。推荐手工命令统一写成：`set -a; . /etc/quant-sosofl/env.phase_e; set +a; python -m tools.execute_plan ...`。

## 为什么要放在服务器执行

- 避免本机命令行/沙箱对复杂引号、重定向、`bash -lc` 的不兼容导致误判或卡住
- 固定 repo root 与 venv 路径，减少“跑错目录/跑错 python”的概率
- 输出固定结构（结论 + 证据三元组 + NEXT），更适合作为群内留痕/日报口径
