# 本地 vs 服务器差异对照（Phase E）

本文用于回答“服务器和本地是否一样”，并给出可复现的核对方法。结论口径：**以代码指纹 + 配置/开关 + OUTPUT_DIR 产物**三者一致为准。

更新时间：2026-02-04（以最后一次生成本文件时的采样为准）

## 1) 一句话结论

- 本文记录一次“本地与服务器不一致”的采样与差异定位；该情况属于发布失误/事故，不是常态
- 正常目标状态：本地验证通过后，服务器 `/opt/quant-sosofl` 应与本地 release 指纹一致（content_hash/sha256sum 可核验）
- 服务器运行态由 systemd + `/etc/quant-sosofl/env.phase_e` 决定；本地多由当前终端环境/脚本决定
- 需要对齐时，推荐走 release bundle 发布，让服务器 `/opt/quant-sosofl` 与本地构建指纹一致

## 2) 代码版本（最重要）

| 项 | 本地 | 服务器 |
|---|---|---|
| Repo 路径 | `E:\quant-sosofl` | `/opt/quant-sosofl` → `/opt/quant-sosofl_releases/sync_20260204_165245/repo` |
| build_info 指纹 | content_hash=`16e120c6d8c2c53e9fed27f238b668400967dec91ab20b41bb0feadda4f6e2ad`，file_count=`495` | content_hash=`931b1f3c36a48f1b0711b890ae0d3d81ebe37c1094f4aba8cf4e516dee5ab446`，file_count=`495` |

### 2.1 差异明细（已定位）

在 Phase E 的指纹口径（Python 入口/核心模块 + deploy/systemd + scripts + requirements）下，差异如下：

- **内容不同（2 个文件）**
  - `deploy/systemd/quant-sosofl-phasee-pipeline-controller.service`
  - `deploy/systemd/quant-sosofl-phasee-strategy-refresh.service`
- **本地新增（1 个文件，不影响线上运行态）**
  - `scripts/fingerprint_from_relpaths.sh`

解释：上述 2 个 systemd service 文件的差异，会影响“控制面互斥锁”的路径选择，从而影响控制面并发写盘风险；其余指纹覆盖范围内的文件与服务器 release 一致。

核对命令：

- 本地（只打印，不落盘）：

```bash
python -m tools.write_build_info --repo-dir .
```

- 服务器：

```bash
readlink -f /opt/quant-sosofl
cat /opt/quant-sosofl/build_info.json || true
```

## 3) 运行环境与依赖

| 项 | 本地 | 服务器 |
|---|---|---|
| OS | Windows | Ubuntu 24.04.2 LTS |
| Python | 3.11.9 | 3.12.3 |
| venv | `E:\quant-sosofl\.venv` | `/opt/quant-sosofl/.venv` |

说明：即使代码一致，不同 OS / Python 版本也可能导致边角行为差异（例如网络/证书/文件锁/路径分隔符等）。

## 4) Phase E 关键配置与开关（影响行为）

服务器由 `/etc/quant-sosofl/env.phase_e` 驱动（采样值）：

- OUTPUT_DIR=`/var/lib/quant-sosofl/phase_e_current`
- LOCK_DIR=`/var/lib/quant-sosofl/phase_e_locks`
- EXECUTOR_MODE=`LIVE`
- BINANCE_TESTNET=`1`
- APPLY_EXECUTION_PLAN=`0`
- CONFIRM_EXECUTE_PLAN=`0`
- ACCEPTANCE_PROFILE=`rollout_300_canary`

核对命令（服务器）：

```bash
for k in OUTPUT_DIR LOCK_DIR EXECUTOR_MODE BINANCE_TESTNET APPLY_EXECUTION_PLAN CONFIRM_EXECUTE_PLAN ACCEPTANCE_PROFILE; do
  grep "^${k}=" /etc/quant-sosofl/env.phase_e || true
done
```

## 5) systemd 拓扑（谁在驱动“无人值守闭环”）

控制面相关 timers（采样值）：

- `quant-sosofl-phasee-plan-publish.timer`：disabled
- `quant-sosofl-phasee-strategy-refresh.timer`：disabled
- `quant-sosofl-phasee-pipeline-controller.timer`：enabled（推荐最终形态）

核对命令（服务器）：

```bash
for u in quant-sosofl-phasee-plan-publish.timer quant-sosofl-phasee-strategy-refresh.timer quant-sosofl-phasee-pipeline-controller.timer; do
  echo -n "$u "
  systemctl is-enabled $u 2>/dev/null || echo disabled
done
systemctl list-timers --all | grep quant-sosofl-phasee- || true
```

完整映射（unit → ExecStart → 互斥锁 → 产物）见：

- [phase_e_artifacts_matrix.md](file:///e:/quant-sosofl/docs/phase_e_artifacts_matrix.md)

## 6) OUTPUT_DIR 关键产物（事实源）

服务器 `OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current`（采样时刻文件 mtime）：

- `execution_plan_latest.txt`：2026-02-04 16:54:37 +0800
- `plan_publish_report.json`：2026-02-04 16:54:37 +0800
- `pipeline_report.json`：2026-02-04 17:04:09 +0800
- `decision_bundle.json`：2026-02-04 17:04:09 +0800
- `status_snapshot.json`：2026-02-04 17:40:18 +0800
- `healthcheck.json`：2026-02-04 17:46:07 +0800
- `ops_state.json`：2026-02-04 17:46:02 +0800

核对命令（服务器）：

```bash
OUT=/var/lib/quant-sosofl/phase_e_current
for f in execution_plan_latest.txt plan_publish_report.json pipeline_report.json decision_bundle.json status_snapshot.json healthcheck.json ops_state.json; do
  if [ -e "$OUT/$f" ]; then
    ls -la --time-style=full-iso "$OUT/$f"
  else
    echo "MISSING:$f"
  fi
done
```

## 7) 对齐建议（最短路径）

当你希望“本地改完 → 线上行为与本地一致”：

1. 用 release bundle 发布到服务器（保证服务器 `/opt/quant-sosofl` 指向同一份代码与依赖）
2. 在服务器确认 `build_info.json` 的 `content_hash` 与本地一致
3. 核对 `/etc/quant-sosofl/env.phase_e` 中关键开关是否符合预期
4. 以 `OUTPUT_DIR` 产物推进为准验证（`healthcheck.json`、`decision_bundle.json`、`pipeline_report.json` 的时间戳持续刷新）
