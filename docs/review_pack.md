# 跨部门评审材料包（发布列车 / 风险矩阵 / SOP）

## 1. 评审目标

- 在进入实施与放量前，对“需求、架构、契约、风险、验收、回滚”达成一致
- 用可执行的契约与门禁替代口头约定，避免补丁式开发

## 2. 必读文档（本次评审输入）

- 需求与成功标准：`docs/design_requirements.md`
- 架构与模块边界：`docs/architecture.md`
- 运行契约（OUTPUT_DIR / profiles / 禁止项）：`docs/operational_contracts.md`
- 生产链 SOP：`docs/production_chain_sop.md`
- 运维手册：`docs/ops_runbook.md`
- 放量与盈利验证：`docs/prod_profit_rollout.md`

## 3. 统一口径（评审必须确认）

- **唯一真根**：所有产物读写以 `OUTPUT_DIR` 为根；默认值为 `reports`（禁止再隐式回退扫固定目录）。\n
- **分阶段发布**：分钟级 → 小时级 → 长跑级 → 小资金四档放量；任何阶段触发回退条件则立即 ONLY_REDUCE。\n
- **可审计**：profile/env/risk_policy/plan 的路径+hash 必须在验收 run 内留痕。\n

## 4. 风险矩阵（预判与对策）

| 风险 | 影响 | 预防 | 监测信号 | 处置/回滚 |
|---|---|---|---|---|
| 并发多实例 | 重复下单/状态撕裂 | 单实例互斥（Linux flock/Windows mutex）+ systemd 约束 | 多个 loop 进程；锁文件被占用 | 停止多余实例；保留事故包；恢复后重跑 smoke gate |
| 执行计划误取 | 执行错误目标仓位 | 只允许从 `EXECUTION_PLAN` 或 `OUTPUT_DIR` 内选择；记录 plan hash | executor 选用的 plan 路径/hash 变化异常 | 立即 ONLY_REDUCE；回滚到上一版 plan；复盘目录与发布策略 |
| 输出串档 | 门禁误判、观测失真 | `OUTPUT_DIR` 唯一真根；产物分区带 run_id | daily_status 与实际产物不一致 | 修正环境；回收旧产物；重新生成日报/验收留痕 |
| env 透传不一致 | 同一次流程配置分裂 | profile env overlay 统一注入；subprocess 全部传同一 env | 同一 run 内 risk_policy_path/OUTPUT_DIR 不一致 | 立即停止扩张；统一环境后重跑 gate |
| API/对账异常 | 误持仓、无法解释 PnL | fail-closed + ONLY_REDUCE；对账 severity 强制门禁 | recon severity!=OK；risk_mode!=NORMAL | ONLY_REDUCE；生成事故包；排查网络/密钥/限频 |

## 5. 实施路径与验收标准（评审输出）

- 交付物 A（契约固化）：schema 与禁止项清单通过评审\n
- 交付物 B（输出与配置统一）：切换 OUTPUT_DIR 后全链路仍可运行且不串档\n
- 交付物 C（互斥与 fail-closed）：重复启动不会产生第二实例；异常不会默认放行\n
- 交付物 D（放量档位）：rollout profiles 与风险限额绑定且可追溯\n
- 交付物 E（回归基线）：一键检查通过，P0/P1 风险点有回归用例\n
- 交付物 F（数据验证）：统计报告可回归生成并进入 daily_status\n

## 6. 回滚策略（必须可执行）

- **快速止血**：`python tools/ops_pause.py on`\n
- **恢复开仓**：`python tools/ops_pause.py off`\n
- **回滚配置**：切回上一档 profile 或上一版 `RISK_POLICY_PATH` 指向的风控文件\n
- **回滚代码**：回退到上一版已验证 release 产物（必须确保门禁留痕可追溯）\n

## 7. 持续优化机制（评审确认）

- 每周复盘：以 `ops_stats_report.json` 与 gate 失败分布驱动改进\n
- 变更准入：任何变更必须更新契约/测试/门禁阈值或给出不变更理由\n

