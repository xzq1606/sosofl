# 服务器上线核验清单（代码一致性 + 运行契约）

用途：在不依赖服务器 git 元信息的情况下，快速确认“服务器代码/配置与本地 release 一致”，并确保运行契约（env/OUTPUT_DIR/systemd）正确。

输入：
- 本地 release 产物目录：`release_artifacts/<release-name>/`
- 服务器部署目录：例如 `/opt/quant-sosofl`
- 服务器 env 文件：例如 `/etc/quant-sosofl/env.mainnet`

## 1) 代码一致性核验（必须）

### 1.1 核验包体 hash（部署前/后都可）

在服务器上（release zip 仍在 `/tmp` 或已留存任意位置）：

```bash
sha256sum /tmp/quant-sosofl_<release-name>.zip
```

对比本地 `sha256sum.txt` 中第一行（zip 文件名对应的 hash）。

### 1.2 核验 REPO_CONTENT_HASH（部署后）

在服务器的 repo 根目录：

```bash
cd /opt/quant-sosofl
python -m tools.repo_fingerprint
```

输出应等于本地 `sha256sum.txt` 中的 `REPO_CONTENT_HASH` 值。

### 1.3 核验关键文件 sha256（部署后）

在服务器的 repo 根目录：

```bash
cd /opt/quant-sosofl
sha256sum \
  tools/phase_gate.py \
  tools/production_gate.py \
  src/strategies/trend_short.py \
  src/core/backtest_engine.py \
  run_universe_rank.py \
  configs/daily_pipeline_mainnet_rollout_100.json \
  configs/risk_policies/risk_policy_rollout_100.json \
  configs/profiles/rollout_100.json \
  configs/strategy_allocations/mainnet_rollout_100.json
```

逐行对比本地 `sha256sum.txt` 中对应路径的 hash。

### 1.4 一键核验（推荐）

把本地的 `sha256sum.txt` 拷到服务器任意位置（例如 `/tmp/sha256sum.txt`），然后在服务器 repo 根目录执行：

```bash
cd /opt/quant-sosofl
python -m tools.release_verify --repo-dir /opt/quant-sosofl --sha256sum /tmp/sha256sum.txt
```

## 2) 运行契约核验（必须）

### 2.1 OUTPUT_DIR 不变

核验 env 文件（示例）：

```bash
sudo sed -n '1,200p' /etc/quant-sosofl/env.mainnet | grep -E '^(OUTPUT_DIR)=' || true
```

要求：
- OUTPUT_DIR 与升档前一致
- 不清理 `phase_gate_history.jsonl` 等历史证据链

### 2.2 rollout_100 四件套一致

```bash
sudo sed -n '1,200p' /etc/quant-sosofl/env.mainnet | grep -E '^(PIPELINE_CONFIG|RISK_POLICY_PATH|ACCEPTANCE_PROFILE)=' || true
```

期望（升档到 100 时）：
- `PIPELINE_CONFIG=configs/daily_pipeline_mainnet_rollout_100.json`
- `RISK_POLICY_PATH=configs/risk_policies/risk_policy_rollout_100.json`
- `ACCEPTANCE_PROFILE=rollout_100`

### 2.3 systemd 单元指向正确

```bash
systemctl cat quant-sosofl-mainnet-executor-loop.service | sed -n '1,160p'
systemctl cat quant-sosofl-mainnet-daily-pipeline.service | sed -n '1,200p'
systemctl cat quant-sosofl-mainnet-phase-gate.service | sed -n '1,200p'
```

关注点：
- `WorkingDirectory` 指向 `/opt/quant-sosofl`
- `EnvironmentFile` 指向 `/etc/quant-sosofl/env.mainnet`（或你实际使用的主网 env）

### 2.4 OUTPUT_DIR 内 build_info 不缺失（建议）

目的：避免一键工具/证据链需要“全仓 hash”才能识别版本漂移；并保证发布后 OUTPUT_DIR 证据自洽。

检查（Phase E 示例）：

```bash
ls -la /var/lib/quant-sosofl/phase_e_current/build_info.json
cat /var/lib/quant-sosofl/phase_e_current/build_info.json | head -n 50
```

期望：
- `content_hash` 存在且非空
- 与 `/opt/quant-sosofl/build_info.json` 的 `content_hash` 一致

## 3) 上线后快速自检（建议）

### 3.1 产物侧：立即生成一份快照

```bash
cd /opt/quant-sosofl
. .venv/bin/activate
python -m tools.ops_snapshot --env-file /etc/quant-sosofl/env.mainnet --pretty
```

### 3.2 门禁侧：跑一次 smoke 或 production_gate 留痕

```bash
cd /opt/quant-sosofl
set -a
source /etc/quant-sosofl/env.mainnet
set +a
python -m tools.production_gate --profile rollout_100
```

产物期望：
- `healthcheck.json` 内 `policy_hash` 存在、时间漂移字段正常
- `phase_gate_latest.json` 的 verdict/blockers 可解释
