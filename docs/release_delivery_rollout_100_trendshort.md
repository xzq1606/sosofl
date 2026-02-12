# 发布交付物：升档到 100 + TrendShort 修复（可回滚）

目标：把“升档到 rollout_100 的配置 + TrendShort 修复”作为一份可复制到服务器的 release 包交付，并提供可执行的回滚路径与核验方式。

约束：
- 不切换 OUTPUT_DIR（避免证据链断裂）
- 不在交付物中包含 secrets（如 Binance key）

## 1) 本地产出交付物（zip + 指纹）

在仓库根目录执行（Windows / Linux 均可）：

```bash
python -m tools.release_bundle --release-name mainnet_rollout100_trendshort_YYYYMMDD
```

产物目录（默认）：
- `release_artifacts/<release-name>/quant-sosofl_<release-name>.zip`
- `release_artifacts/<release-name>/sha256sum.txt`
- `release_artifacts/<release-name>/release_meta.json`
- `release_artifacts/<release-name>/build_info.json`

如果希望产物写到指定目录：

```bash
python -m tools.release_bundle --release-name mainnet_rollout100_trendshort_YYYYMMDD --out-dir reports/releases
```

## 2) 交付清单（给服务器部署者）

必须交付：
- `quant-sosofl_<release-name>.zip`（可部署包）
- `sha256sum.txt`（关键文件 + 包体指纹，用于一致性核验）
- `release_meta.json`（发布元信息：content_hash、关键文件 hash、包体 hash）

建议一并交付（验收证据链）：
- 对应 release 的 `tools.production_gate` 产物目录（如 `reports/` 中的 gate/soak 报告）
- TrendShort 90 天回测证据（如果你已跑完）：`tools/trendshort_backtest.py` 的输出目录（trades/funding/snapshots）

## 3) 部署方式（两选一）

### 3.1 推荐：用一键部署脚本（含自动备份/失败回滚）

在 Windows PowerShell（本机）：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\phase0_deploy_server.ps1 `
  -Server quant-sosofl-server -User root -KeyPath C:\Users\<you>\.ssh\<key>.pem `
  -RemoteRepoDir /opt/quant-sosofl -EnvFile /etc/quant-sosofl/env.mainnet `
  -OutputDir /var/lib/quant-sosofl -BackupRoot /var/backups/quant-sosofl `
  -ZipPath <path-to-quant-sosofl_<release-name>.zip> `
  -VerifyRelease -Sha256SumPath <path-to-sha256sum.txt>
```

说明：
- 如果你不传 `-ZipPath`，脚本会在本机重新打包仓库并部署（不推荐用于“可交付 release”场景）。
- `-VerifyRelease` 会把 `sha256sum.txt` 上传到远端，并在 bootstrap 后执行 `python -m tools.release_verify` 做一致性核验。

如果你希望脚本自行打包并部署（不绑定 release 交付物），可省略 `-ZipPath/-VerifyRelease/-Sha256SumPath`：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\phase0_deploy_server.ps1 `
  -Server quant-sosofl-server -User root -KeyPath C:\Users\<you>\.ssh\<key>.pem `
  -RemoteRepoDir /opt/quant-sosofl -EnvFile /etc/quant-sosofl/env.mainnet `
  -OutputDir /var/lib/quant-sosofl -BackupRoot /var/backups/quant-sosofl
```

说明：
- 脚本会在远端执行 `deploy/bootstrap/bootstrap_linux.sh`，自动创建备份点，并在失败时回滚。
- `EnvFile` 请使用你主网实际注入的 env 文件路径（示例写成 `env.mainnet`）。

### 3.2 手动：scp + 远端解压 + bootstrap

```bash
scp quant-sosofl_<release-name>.zip root@<server>:/tmp/
ssh root@<server>
cd /opt/quant-sosofl
unzip -oq /tmp/quant-sosofl_<release-name>.zip -d /opt/quant-sosofl
bash /opt/quant-sosofl/deploy/bootstrap/bootstrap_linux.sh \
  --repo /opt/quant-sosofl \
  --env-file /etc/quant-sosofl/env.mainnet \
  --output-dir /var/lib/quant-sosofl \
  --backup-root /var/backups/quant-sosofl
```

## 4) 回滚（必须可执行）

优先原则：先止血，再回滚代码/配置。

### 4.1 立即止血（不断链）

在服务器（repo 目录任意）：

```bash
cd /opt/quant-sosofl
. .venv/bin/activate
python -m tools.ops_pause on
```

### 4.2 回滚到上一版代码（推荐走 bootstrap 自动备份）

如果你是通过 `bootstrap_linux.sh` 部署的：部署前会在 `--backup-root` 下生成备份目录；回滚最稳妥的方式是直接按备份目录恢复，并重启相关 systemd 单元（以你实际启用的 mainnet 单元为准）。

最低回滚目标：
- 恢复 `/opt/quant-sosofl` 到上一版本代码
- 保持 `OUTPUT_DIR` 不变
- 恢复 `/etc/quant-sosofl/env.mainnet` 中的 PIPELINE_CONFIG / RISK_POLICY_PATH / ACCEPTANCE_PROFILE 到上一档

回滚后观察（至少 30–60 分钟）：
- `phase_gate_latest.json` 不持续 HALT
- `healthcheck.json` 与 `reconciliation_report.jsonl` 无高频严重告警

## 5) TrendShort 修复影响面验证（白名单对比）

如果你在修复前后各保留了一份 `universe_whitelist_*.csv / universe_rank_*.csv`，可直接用工具输出差异清单：

```bash
python -m tools.universe_diff whitelist --a <before_whitelist.csv> --b <after_whitelist.csv> --out-dir reports/universe_diff_whitelist
python -m tools.universe_diff rank --a <before_rank.csv> --b <after_rank.csv> --out-dir reports/universe_diff_rank
```
