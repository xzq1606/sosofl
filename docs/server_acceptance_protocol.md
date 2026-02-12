# 服务器落地验收协议（Production Source of Truth）

服务器是项目最终落地与真实盈利发生的地方；因此“运行态事实”必须以服务器的 `OUTPUT_DIR` 产物与 systemd 运行态为准。

同时，发布契约要求：本地验证通过后部署到服务器，服务器必须与本地 release 一致；出现不一致属于发布失误/事故，不是常态，必须按本文协议核验并修复。

本文提供一套可复现、可审计、可自动化的服务器验收协议：用于部署后验收、持续巡检、漂移定位与快速止血。

## 1) 服务器真相层（必须对齐的三件事）

1) **代码一致性**：`/opt/quant-sosofl` 指向的版本必须可验证（release verify + build_info）
2) **运行契约**：`/etc/quant-sosofl/env.phase_e` 的关键开关必须符合阶段（DRY_RUN/Testnet/LIVE）
3) **产物推进**：`OUTPUT_DIR` 的关键产物必须持续刷新（否则系统失明）

## 2) 部署后 5 分钟验收（最小集）

### 2.1 systemd 拓扑（服务/定时器在跑）

检查点：executor_loop 常驻在跑；必要 timer 在跑；无旧拓扑干扰。

```bash
systemctl status quant-sosofl-phasee-executor-loop.service --no-pager
systemctl list-timers --all | grep quant-sosofl-phasee- || true
```

### 2.2 运行契约（env.phase_e）

检查点：`OUTPUT_DIR`/`LOCK_DIR` 分离且为绝对路径；`EXECUTOR_MODE` 与 testnet/mainnet 开关符合当前阶段。

```bash
grep -E '^(OUTPUT_DIR|LOCK_DIR|EXECUTOR_MODE|BINANCE_TESTNET|APPLY_EXECUTION_PLAN|CONFIRM_EXECUTE_PLAN|ACCEPTANCE_PROFILE)=' \
  /etc/quant-sosofl/env.phase_e || true
```

### 2.3 代码一致性（release verify）

检查点：release 的 `sha256sum.txt` 与 repo 文件 sha256 一致；repo content_hash 一致。

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.release_verify \
  --repo-dir /opt/quant-sosofl \
  --sha256sum /opt/quant-sosofl/sha256sum.txt \
  --write-report "$OUTPUT_DIR/release_verify_report.json"
```

### 2.3.1 默认发布契约（本地验证通过 → 必须部署并验收）

本仓库默认约定：
- 只要本地验证通过且变更影响线上行为（代码/配置/systemd），就必须部署到服务器并完成本节验收；否则属于“发布缺口”，会造成误判（以为修好了，线上其实没生效）。
- 若明确要“只做本地/只读/不触达服务器”，必须在任务描述里显式声明。

最小发布清单（推荐）：
- 同步被改动的文件到 `/opt/quant-sosofl/`（代码/配置）
- 若改动 systemd：同步到 `/etc/systemd/system/` 并 `systemctl daemon-reload`
- 重启受影响的 service/timer（只重启必要集合，避免扰动）
- 立即跑本节 2.1–2.4 的验收并把报告写入 OUTPUT_DIR（至少 `release_verify_report.json`）

发布包形态建议：
- 服务器只承载“自动化做空盈利系统”的运行必需内容，不需要 docs/tests/scripts 等开发材料。
- 推荐使用 `tools.release_bundle --mode runtime_phasee` 生成运行时最小包（排除 docs/tests/scripts/data 等），再部署到服务器的 release 目录并切换 `/opt/quant-sosofl` 指针。
  - 等价入口：`python -m tools.quantctl release bundle --mode runtime_phasee ...`

等价（推荐统一入口）：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.quantctl release verify --repo-dir /opt/quant-sosofl --sha256sum /opt/quant-sosofl/sha256sum.txt
```

### 2.4 产物推进（系统是否“还活着”）

检查点：关键产物 mtime 持续推进；`healthcheck.json` 新鲜；无对账失败。

```bash
OUT="${OUTPUT_DIR:-/var/lib/quant-sosofl/phase_e_current}"
for f in healthcheck.json reconciliation_report.jsonl risk_events.jsonl alerts.jsonl decision_bundle.json pipeline_report.json; do
  ls -la --time-style=full-iso "$OUT/$f" 2>/dev/null || echo "MISSING:$f"
done
```

## 3) 持续巡检（每天/每小时该看什么）

### 3.1 运维快照（把“现在是什么状态”落盘）

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.ops_snapshot --pretty
```

等价（推荐统一入口）：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.quantctl ops snapshot --pretty
```

### 3.2 连续性检查（产物断档/卡死的机器判定）

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.phase_e_continuity_check --output-dir "$OUTPUT_DIR" --write-alert
```

等价（推荐统一入口）：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.quantctl phasee judge continuity --window-minutes 60 --write-alert
```

### 3.3 放量一致性检查（profile 与风险上限/short-only 对齐）

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.rollout_profile_consistency_check --output-dir "$OUTPUT_DIR"
```

等价（推荐统一入口）：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.quantctl phasee rollout profile-consistency
```

## 4) 漂移定位（本地 vs 服务器为什么不一致）

原则：只谈“可验证差异”。

- 代码差异：`build_info.json` / content_hash / sha256sum
- 配置差异：`env.phase_e`、profile、risk_policy
- 产物差异：`OUTPUT_DIR` 的事实（执行/对账/风险模式）

推荐阅读：

- 本地 vs 服务器差异对照：`docs/handover/local_vs_server_diff.md`
- 服务器部署核验清单：`docs/server_deploy_verification_checklist.md`

## 5) 止血与恢复（服务器优先）

任何不确定性先止血，再排障（盈利系统的经济风险优先）。

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.ops_pause on --reason "investigate"
/opt/quant-sosofl/.venv/bin/python -m tools.ops_pause status
```

等价（推荐统一入口）：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.quantctl ops pause on --reason "investigate"
/opt/quant-sosofl/.venv/bin/python -m tools.quantctl ops pause status
```

恢复：

```bash
/opt/quant-sosofl/.venv/bin/python -m tools.ops_pause off --reason "resume"
```

等价（推荐统一入口）：

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.quantctl ops pause off --reason "resume"
```

## 6) 一键验收（推荐给模型/交接的默认入口）

```bash
cd /opt/quant-sosofl
/opt/quant-sosofl/.venv/bin/python -m tools.quantctl server acceptance --repo-dir /opt/quant-sosofl --sha256sum /opt/quant-sosofl/sha256sum.txt --run-production-gate --continuity-write-alert
```
