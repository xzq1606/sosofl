---
name: "quant-config"
description: "管理配置与运行契约（profiles/risk_policy/env/OUTPUT_DIR）。当用户改配置、加开关或排查配置不生效时调用。"
---

# Quant Config（配置与契约）

## 何时调用

- 修改 `configs/` 下的 profile、risk_policy、里程碑验收阈值
- 调整环境变量（如 OUTPUT_DIR、LOCK_DIR、PIPELINE_CONFIG）导致行为变化
- 排查“配置没生效/线上与本地不一致/产物目录不对”

## 你需要提供

- 目标运行场景：testnet / mainnet dryrun / mainnet live
- 当前启用的配置文件路径（profile、risk_policy、pipeline_config）
- 关键环境变量值（仅值本身，不含任何 Secrets）

## 助手应输出

- 当前场景的“配置清单”：哪些文件/变量共同决定行为
- 配置优先级与覆盖关系（按仓库实际实现解释）
- 可复现的最小验证步骤：跑一次只读检查或生成一次产物证明生效

## 输出格式

- 生效路径：哪些配置/环境变量最终被使用（含优先级）
- 风险提示：哪些改动会影响线上行为/产物口径
- 回归验证：1-3 条命令验证配置已生效（优先只读）

## 约束与原则

- 配置变更必须可回滚：保留旧文件或生成差异对比
- 生产环境禁止写入仓库默认配置：用 profile 分层与 env 注入表达差异
- 一切以 OUTPUT_DIR 产物为事实源，必要时输出“该配置影响哪些产物字段/阈值”
