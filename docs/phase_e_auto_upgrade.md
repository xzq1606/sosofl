# Phase E Auto Upgrade（2k → 5k）

## 目标

当 `rollout_2k` 连续通过 Production Gate 达标后，自动切换到 `rollout_5k` 继续运行以收集更多数据。

## 触发条件

- 在 `OUTPUT_DIR/acceptance_runs/*/production_gate_report.json` 中，最新连续 `N=8` 次满足：
  - `ok=true`
  - `profile=rollout_2k`
  - `failed=[]`

## 放量保护（避免升档过快）

Auto Upgrade 除了连续 gate 通过之外，还支持两类“阻断条件”，用于避免 5k→15k 这类 3 倍放大在很短时间内发生。

### 0) 裁判阻断（decision_bundle）

- 若 `OUTPUT_DIR/decision_bundle.json` 存在，并且其中包含 `suggested_actions: HOLD_UPGRADE/DO_NOT_UPGRADE`，则 Auto Upgrade 会阻断升档。
- 目的：把“升级是否安全”的口径收敛到统一裁判文件，避免各脚本各自发明一套阈值。

### 1) 最小观察时间（min soak）

- 默认：`rollout_2k`=6h，`rollout_5k`=24h，`rollout_15k`=24h（按连续 gate 覆盖窗口计算）
- 可通过环境变量覆盖：
  - `PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC=<seconds>`（全局）
  - 或 `PHASEE_AUTO_UPGRADE_MIN_SOAK_SEC_ROLLOUT_5K=<seconds>`（按档位）

触发不足时会在 `OUTPUT_DIR/phase_e_auto_upgrade_state.json` 与 `OUTPUT_DIR/alerts.jsonl` 记录：`note=blocked_min_soak`。

### 2) 盈利门槛（profitability）

- 支持按最近 N 天日报净收益的累计值阻断升档：
  - `PHASEE_AUTO_UPGRADE_MIN_PNL_DAYS=<N>`
  - `PHASEE_AUTO_UPGRADE_MIN_SUM_NET_INCOME=<float>`
- 数据源：`OUTPUT_DIR/live_pnl_daily.csv`

触发不足时会记录：`note=blocked_profitability`，并在 payload 中附带 `pnl.days_covered/sum_net_income/last_days`。

## 动作

触发后会自动完成以下变更：

- 默认处于“半自动”模式：不执行升档写盘动作，只写入 `phase_e_auto_upgrade_state.json` 与 `alerts.jsonl`，并提示设置 `PHASEE_ALLOW_AUTO_UPGRADE=1` 后才允许真实升档。
- 写入 `/etc/quant-sosofl/env.phase_e`
  - `RISK_POLICY_PATH=configs/risk_policies/risk_policy_rollout_5k.json`
  - `MAX_TOTAL_NOTIONAL=5000`
- 写入 systemd drop-in 覆盖 Production Gate 的 profile：
  - `/etc/systemd/system/quant-sosofl-phasee-production-gate.service.d/override.conf`
  - `PHASEE_PRODUCTION_GATE_PROFILE=rollout_5k`
- `systemctl daemon-reload`
- `systemctl restart quant-sosofl-phasee-executor-loop.service`
- `systemctl restart quant-sosofl-phasee-production-gate.timer`
- 追加证据到 `OUTPUT_DIR/alerts.jsonl`（kind=`phase_e_auto_upgrade`）

## 组件

- 脚本：`tools/phase_e_auto_upgrade.py`
- systemd：
  - `deploy/systemd/quant-sosofl-phasee-auto-upgrade.service`
  - `deploy/systemd/quant-sosofl-phasee-auto-upgrade.timer`（60s 周期）

## 运维命令

- 查看状态：
  - `systemctl status quant-sosofl-phasee-auto-upgrade.service`
  - `systemctl list-timers --no-pager | grep phasee-auto-upgrade`
- 临时关闭自动升档：
  - `systemctl disable --now quant-sosofl-phasee-auto-upgrade.timer`
