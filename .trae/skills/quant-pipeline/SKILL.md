---
name: "quant-pipeline"
description: "处理选币/回测/生成执行计划（Pipeline）。当用户改策略、回测或 execution_plan 生成逻辑时调用。"
---

# Quant Pipeline（选币 / 回测 / 执行计划）

## 何时调用

- 修改/新增策略（`src/strategies/*`）或回测逻辑（`src/core/*`）
- 执行计划生成异常：plan 缺标的、权重不对、日期不对、格式不对
- 需要把“策略想法”落到可执行的 `execution_plan_*.csv` 并可回放

## 你需要提供

- 目标日期/时间窗口（以及时区假设）
- 入口脚本与配置（例如 pipeline_config）
- 产物样本：一份 execution_plan 与对应 run_id（如有）

## 助手应做

- 梳理 pipeline 输入→中间产物→execution_plan 的链路与契约字段
- 给出“最小可复现”：只运行生成计划，不触发 executor（如果可行）
- 针对策略改动补充回测/单测建议（尽量纯逻辑、无网络依赖）

## 输出格式

- 问题定位：在哪一段逻辑导致偏差（数据、策略、过滤、格式化）
- 修复建议：代码/配置改动点
- 验证方式：生成计划 + 用 gate 或检查脚本验证计划质量

