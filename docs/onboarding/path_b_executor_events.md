# B. 执行闭环（Executor）与事件流

目标：理解执行器如何按计划循环运行，产出哪些“运行态证据”，以及怎么用这些证据判断系统是否健康。

## 入口与主链路

- 循环入口：`run_executor_loop.py`
- 单次执行：`run_executor.py`

## 关键输出（OUTPUT_DIR）

- `healthcheck.json`：最重要的“是否在跑/是否新鲜”信号
- `executor_events.jsonl`：执行事件流（逐笔/逐动作）
- `risk_events.jsonl`：风险事件流（风控触发/拒单/only-reduce 等）
- `reconciliation_report.jsonl`：对账事件流（异常与差异线索）
- `execute_plan_result.json` / `execute_plan_result_dry_run.json`：计划执行结果留痕

## 验收清单（必须会做）

1) 用 `healthcheck.json` 判断执行器是否在持续运行（时间戳是否更新）  
2) 知道 `executor_events.jsonl` 与 `risk_events.jsonl` 的差别，以及各自用来回答什么问题  
3) 知道 dry_run 与真实执行的区别，以及结果文件分别是哪一个

## 最常见的三类问题（按优先级排查）

- 不更新：先看单实例/锁（LOCK_DIR）、再看进程是否仍在跑、再看 systemd/任务计划是否有重启循环
- 大量风险事件：先定位 only-reduce/拒单/限频，再决定是否需要止血（ops_pause）
- 对账差异：先看 reconciliation 事件流，再看交易所 API 与时间同步
