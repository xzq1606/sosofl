# quantctl：统一入口（聚合能力，避免零碎脚本）

目标：把常用的“门禁、裁判、止血、发布核验”收敛到一个可审计的入口，减少到处找脚本/记命令的成本。

入口：

```bash
python -m tools.quantctl --help
```

通用参数：

- `--output-dir <dir>`：覆盖 `OUTPUT_DIR`（不传则使用环境变量）
- `--dry-run`：只打印将执行的 `python -m tools.*` 命令，不实际执行（用于审计/演练）

## 1) 自检

```bash
python -m tools.quantctl qa run
```

## 2) 止血/恢复开仓（写 ops_state.json）

```bash
python -m tools.quantctl ops pause on --reason "manual_stop"
python -m tools.quantctl ops pause off --reason "resume"
python -m tools.quantctl ops pause status
```

## 2.1 运维快照（服务器验收/排障起点）

```bash
python -m tools.quantctl ops snapshot --pretty
```

## 3) Phase E（裁判与放量链路）

### 3.1 裁判：Pipeline controller（写入 pipeline_report / decision_bundle 等）

```bash
python -m tools.quantctl phasee judge pipeline --policy configs/phase_e_pipeline_policy.json
```

如需执行带副作用的步骤（例如升级尝试），使用 `--apply`：

```bash
python -m tools.quantctl phasee judge pipeline --apply
```

### 3.2 裁判：自动结论（只得出结论，不做升档写盘）

```bash
python -m tools.quantctl phasee judge conclude --write-latest --write-alert
```

### 3.3 裁判：状态快照（聚合当前运行态）

```bash
python -m tools.quantctl phasee judge status-snapshot
```

### 3.3.1 裁判：连续性检查（产物是否断档/卡死）

```bash
python -m tools.quantctl phasee judge continuity --window-minutes 60 --write-alert
```

### 3.4 门禁：production_gate / testnet_live_gate

```bash
python -m tools.quantctl phasee gate production --profile rollout_300
python -m tools.quantctl phasee gate testnet-live --window-minutes 30 --min-loops 10 --max-error-rate 0.05 --require-live-mode
```

### 3.5 放量：升档（默认 dry-run）

```bash
python -m tools.quantctl phasee rollout upgrade --current-profile rollout_2k
python -m tools.quantctl phasee rollout upgrade --current-profile rollout_2k --execute
python -m tools.quantctl phasee rollout promote --required-consecutive 3
python -m tools.quantctl phasee rollout promote --required-consecutive 3 --execute
```

### 3.5.1 放量：profile 一致性检查（notional/short-only）

```bash
python -m tools.quantctl phasee rollout profile-consistency
```

### 3.5.2 放量：应用 profile.env 到 env.phase_e（默认 dry-run）

```bash
python -m tools.quantctl phasee rollout apply-env-profile --profile rollout_5k
python -m tools.quantctl phasee rollout apply-env-profile --profile rollout_5k --execute
```

### 3.6 报表：日报与周报

```bash
python -m tools.quantctl phasee report daily-status
python -m tools.quantctl phasee report weekly-profit
python -m tools.quantctl phasee report shadow-cc
python -m tools.quantctl phasee report shadow-cc-calibration --write-report
```

## 4) 发布核验与证据链

### 4.1 Release verify（repo 与 sha256sum 对齐）

```bash
python -m tools.quantctl release verify --repo-dir /opt/quant-sosofl --sha256sum /opt/quant-sosofl/sha256sum.txt
```

### 4.2 Release evidence（hash/env/systemd 摘要）

```bash
python -m tools.quantctl release evidence --repo-dir /opt/quant-sosofl --release-id <release_id>
```

## 4.3 服务器验收（发布契约：服务器必须与本地 release 一致）

一键输出单报告，非 0 表示 NO-GO：

```bash
python -m tools.quantctl server acceptance --repo-dir /opt/quant-sosofl --sha256sum /opt/quant-sosofl/sha256sum.txt --run-production-gate --continuity-write-alert
```

## 5) 一键交接（审计包 + 证据包 + 交接胶囊）

生成两类材料并直接在终端输出可复制的交接胶囊：

- 审计包：ops_snapshot、production_gate、daily_status、系统信息等
- 证据包：decision_bundle、refs、acceptance_runs 等

常用示例（从服务器 env 文件与 repo 路径采集审计信息，同时指定 OUTPUT_DIR）：

```bash
python -m tools.quantctl handoff pack --output-dir <OUTPUT_DIR> --env-file /etc/quant-sosofl/env.phase_e --repo-dir /opt/quant-sosofl --profile smoke
```

可选：指定验收批次（用于打包某一次 acceptance_run 的证据）：

```bash
python -m tools.quantctl handoff pack --output-dir <OUTPUT_DIR> --run-id <acceptance_run_id>
```

可选：指定审计包输出目录（与 OUTPUT_DIR 解耦，仅影响审计包落盘位置）：

```bash
python -m tools.quantctl handoff pack --output-dir <OUTPUT_DIR> --out-dir <AUDIT_OUT_DIR>
```

## 6) 推荐使用方式（盈利型生产系统）

- 日常运行只认 `OUTPUT_DIR` 产物（`decision_bundle.json/pipeline_report.json/alerts.jsonl/...`）
- “止血/恢复”只通过 `ops pause` 控制面入口，避免多写者并发修改
- 放量默认半自动：先产出结论与证据链，再逐步开启自动化开关
