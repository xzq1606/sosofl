# 100 档升档执行清单（可直接复制到 runbook）

场景：主网已完成 rollout_0（dryrun）门禁，准备升到 rollout_100（100 USDT 试水）。

硬约束：
- 不切换 OUTPUT_DIR
- 先止血再放量（默认先 ONLY_REDUCE）

## 0) 前置核验（必须）

在服务器：

```bash
ENV_FILE=/etc/quant-sosofl/env.mainnet
REPO=/opt/quant-sosofl

set -a
source "$ENV_FILE"
set +a

echo "OUTPUT_DIR=$OUTPUT_DIR"
ls -la "$OUTPUT_DIR" | head -n 50
```

检查门禁结论（以 `phase_gate_latest.json` 为准）：

```bash
python3 - <<'PY'
import json,os
p=os.path.join(os.environ["OUTPUT_DIR"],"phase_gate_latest.json")
o=json.load(open(p,"r",encoding="utf-8"))
print("verdict=",o.get("verdict"))
print("can_upgrade=",o.get("can_upgrade"))
print("blockers=",o.get("blockers"))
PY
```

要求：
- `verdict=GO`
- `can_upgrade=true`
- `blockers=[]`

## 1) 止血但不断链（建议先做）

```bash
cd "$REPO"
. .venv/bin/activate
python -m tools.ops_pause on
```

## 2) 修改主网 env（切到 rollout_100）

编辑 `/etc/quant-sosofl/env.mainnet`，同步更新三项：
- `PIPELINE_CONFIG=configs/daily_pipeline_mainnet_rollout_100.json`
- `RISK_POLICY_PATH=configs/risk_policies/risk_policy_rollout_100.json`
- `ACCEPTANCE_PROFILE=rollout_100`

如果本轮要真实成交，还需同时确认（谨慎）：
- `EXECUTOR_MODE=live`
- `APPLY_EXECUTION_PLAN=1`
- `CONFIRM_EXECUTE_PLAN=1`
- `ALLOW_MAINNET_LIVE=1`
- `BINANCE_SECRETS_FILE=/etc/quant-sosofl/binance_mainnet.json`

## 3) 生成新的 execution_plan 并核对

用 systemd 触发一次日 pipeline（不会中断产物链）：

```bash
sudo systemctl start quant-sosofl-mainnet-daily-pipeline.service
sudo journalctl -u quant-sosofl-mainnet-daily-pipeline.service -n 200 --no-pager
```

定位并核对最新计划（文件名由 pipeline 生成）：

```bash
set -a
source "$ENV_FILE"
set +a

ls -lt "$OUTPUT_DIR" | head -n 50
ls -lt "$OUTPUT_DIR"/execution_plan_*.csv 2>/dev/null | head -n 20 || true
```

核对重点：
- 预算/杠杆/目标名义规模符合 100 档预期
- `max_positions` 仍为单标的试水（或你们约定的保守值）

## 4) 跑一次 production_gate（profile=rollout_100，留痕）

```bash
cd "$REPO"
set -a
source "$ENV_FILE"
set +a
python -m tools.production_gate --profile rollout_100
```

期望：
- 产物包含 `policy_hash`、时间偏差、风险状态等关键字段
- 结论可解释（即使是 OBSERVE，也要理由可接受）

## 5) 让 executor 读取新 env（最小重启）

```bash
sudo systemctl restart quant-sosofl-mainnet-executor-loop.service
sudo systemctl status --no-pager quant-sosofl-mainnet-executor-loop.service
```

如你们依赖 timer 生成后续计划，确保 timer 正常：

```bash
systemctl list-timers --all | grep quant-sosofl-mainnet-daily-pipeline || true
```

## 6) 解除止血，进入 100 档试水

```bash
cd "$REPO"
. .venv/bin/activate
python -m tools.ops_pause off
```

## 7) 上线后 4–8 小时观察（必须产物化）

最小观察清单（都在 OUTPUT_DIR 中）：
- `phase_gate_latest.json`：verdict/blockers 持续可解释
- `healthcheck.json`：policy_hash/time_skew 正常
- `execute_plan_result.json`：无 order error/timeout/missing_stop
- `m5_exec_quality_report.json`：滑点/撤单率不恶化
- `reconciliation_report.jsonl`：severity 持续 OK

## 8) 回滚（优先止血）

1) 立即止血：`python -m tools.ops_pause on`
2) 恢复 `/etc/quant-sosofl/env.mainnet` 的三项到上一档（不切 OUTPUT_DIR）
3) `sudo systemctl restart quant-sosofl-mainnet-executor-loop.service`
4) 稳定观察 30–60 分钟后再决定是否重新升档

