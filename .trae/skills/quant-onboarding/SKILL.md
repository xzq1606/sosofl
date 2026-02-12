---
name: "quant-onboarding"
description: "讲解 quant-sosofl 架构、入口与产物契约。新成员上手、需要理解模块边界/数据流时调用。"
---

# Quant Onboarding（项目上手）

## 何时调用

- 新成员第一次接触仓库，需要快速理解“怎么跑/怎么验收/怎么排障”
- 需要解释 Pipeline→Executor→Gates→Ops 的数据流、责任边界与入口文件
- 需要定位某个产物（JSON/JSONL/CSV）由谁生成、被谁消费

## 你需要提供

- 你的目标：想跑通什么场景（testnet / mainnet dryrun / 仅本地门禁）
- 你当前环境：Windows 或 Linux，是否能访问交易所网络
- 你关注的模块：pipeline / executor / risk / gate / reporting / ops

## 交付内容（助手应输出）

- 1 页以内的“系统全景”：模块、入口脚本、关键配置、核心产物
- 跑通最小闭环的步骤（含环境变量与推荐命令）
- 常见坑位清单：OUTPUT_DIR、LOCK_DIR、单实例、时间戳、限频、产物缺失

## 输出格式

- 全景图：入口脚本、关键配置、核心产物（指到文件路径）
- 最小闭环：从本地到可验收的一组命令
- 排障顺序：health → recon → risk → events（只写关键点）

## 约束与原则

- 以仓库现有文档与入口为准，优先引用 `docs/handover/*`、`docs/architecture.md`
- 不输出任何真实密钥；涉及 Secrets 只引用模板文件路径与字段名
- 避免“拍脑袋”的框架假设：本项目不是 Web 服务框架，入口以 `run_*.py` 与 `tools/*` 为主

## 示例

用户：新同学想知道从生成计划到执行的全链路怎么跑？

助手：解释入口脚本、配置文件、输出产物位置，并给出 testnet 的最小运行步骤与验收命令。
