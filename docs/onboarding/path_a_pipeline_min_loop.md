# A. 计划生成（Pipeline）最小闭环

目标：能在本地生成当天执行计划，并知道它由哪些输入决定、输出到哪些产物、如何验证“跑对了”。

## 你需要知道的入口与输入

- 入口脚本：`run_daily_pipeline.py`
- 典型配置：`configs/daily_pipeline_*.json`
- 白名单：`configs/whitelists/*`

## 你会得到的输出（OUTPUT_DIR）

以下产物以 `OUTPUT_DIR` 为根目录落盘：

- `execution_plan_YYYYMMDD.csv`（今天要做的计划）
- `runs/<run_id>/manifest.json`（追溯：这次跑用的输入/参数/版本信息）

## 验收清单（跑完后必须能回答）

1) 今天的 `execution_plan_YYYYMMDD.csv` 是否存在、是否与预期 universe 对齐？  
2) `runs/<run_id>/manifest.json` 能否解释“它记录了什么、用来排查什么”？  
3) 如果计划不符合预期，你知道应该先看：配置（profile）还是白名单还是成本假设？

## 常见故障与定位

- 计划为空或数量明显不对：先检查 `configs/whitelists/` 与 pipeline 配置文件是否匹配当前 profile
- 产物写到意外目录：优先确认 `OUTPUT_DIR` 的来源与覆盖逻辑（见 `tools/runtime_env.py`）
