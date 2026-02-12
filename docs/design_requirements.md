# QuantSoSoFl 需求分析（业务与技术）

## 1. 项目目标

- 把“选币 → 计划 → 执行 → 对账 → 验收 → 投产/放量 → 回滚/降级”固化为可回归的发布列车
- 以证据驱动上线：任何结论都必须能从产物回放与复现

## 2. 成功标准（硬指标）

### 2.1 安全与风控

- 单实例：同一环境同一输出根目录下，执行回路只能有一个实例
- 幂等：同一执行计划在同一轮次内不会因为重启/重跑导致重复动作
- fail-closed：关键状态不可读/关键依赖不可用时，默认拒绝扩张风险；必要时进入 ONLY_REDUCE

### 2.2 可审计与可回放

- 关键输入（risk_policy / profile / execution_plan / manifest）必须记录路径 + sha256
- 关键决策必须以事件形式落盘（append-only），可按 run_id 回放

### 2.3 可观测与可运营

- 所有产物读写统一以 `OUTPUT_DIR` 为唯一真根
- 日状态/事故包/验收 run 可一键定位（无需人工猜目录）
- 四档放量（rollout_1k/5k/15k/25k）与回退条件明确且可执行

## 3. 业务需求清单

- 支持 testnet smoke、2h/3h soak、24h 长跑三类验收 profile
- 支持小资金四档放量，且每档的风控限额与门禁 profile 一一绑定
- 支持一键止血（ONLY_REDUCE + pause_entries）与恢复条件
- 支持事故包：自动收集近期关键产物与告警，便于复盘

## 4. 技术需求清单

- 输出目录契约：`OUTPUT_DIR` 唯一真根；禁止隐式回退固定 `reports/`
- 环境注入契约：systemd EnvironmentFile + profile env overlay；同一链路内的子进程必须使用同一 env
- 并发互斥：Linux 使用 `fcntl.flock`；Windows 使用 Mutex；锁失败默认拒绝启动并告警
- 验收留痕：每次 gate run 必须产出 `acceptance_run.json` 与事件流

## 5. 风险与挑战（设计必须覆盖）

- 并发多实例导致重复执行/状态撕裂
- 执行计划误取（拾取旧目录、跨 run 污染）
- 产物串档（不同 OUTPUT_DIR 或不同 run 的产物覆盖/混用）
- env 透传不一致（同一次 gate 内不同步骤吃到不同配置）
- systemd 重启风暴（异常时反复拉起造成副作用放大）
- 文件系统语义差异（本地盘 vs NFS；锁语义需要明确前置条件）

