## 目的
将“外部依赖抖动”与“内部执行/风控缺陷”分开治理，避免 TESTNET 阶段被单点门禁长期锁死，同时保持对硬风险的 fail-closed。

## 两类预算
### Internal Error Budget（内部预算）
- 范围：止损缺失/止损下单失败（非外部超时）、对账异常、重复 client id、执行兼容性错误、配置错误等。
- 决策：预算超标时冻结发布/冻结升档，只允许 P0 修复与安全修复。

### Dependency Error Budget（依赖预算）
- 范围：connectivity_failed、API 探针超时、交易所返回 502/临时不可达等外部依赖波动。
- 决策：预算超标时不升档，但允许继续产样本与做韧性工程；运行侧采用分级降级（ONLY_REDUCE/pause_entries）并要求可审计证据链。

## 产物与字段（唯一事实源）
### capital_readiness_report.json
- 路径：`$OUTPUT_DIR/capital_readiness_report.json`
- 关键字段：
  - `stage`：TESTNET/MAINNET
  - `inputs.internal_only_reduce_events_cap`
  - `risk.internal_only_reduce_events`
  - `risk.dependency_only_reduce_events`
  - `risk.top_reasons`（内部原因聚类）
  - `risk.top_dependency_reasons`（依赖原因聚类）
  - `risk.top_reasons_bucketed`（内部原因聚类：归一化 bucket，避免 error 字符串高基数）
  - `risk.top_dependency_reasons_bucketed`（依赖原因聚类：归一化 bucket）
  - `risk.internal_only_reduce_last_ts_ms`（窗口内最新 internal ONLY_REDUCE 时间戳，用于解锁倒计时）
- 口径：`internal_only_reduce_events` 参与 BLOCK/PASS 判定；依赖类事件必须统计与告警，但不直接决定 TESTNET 的资本就绪 BLOCK。

### error_budget_report.json
- 路径：`$OUTPUT_DIR/error_budget_report.json`
- 用途：作为“冻结变更/策略选择”输入信号（例如 `freeze_change=true` 时计划生成回退 baseline）。

## 值守判定顺序（避免语义漂移）
1) 行动真相：`healthcheck.json` 与 `ops_state.json`（是否 pause_entries、原因）\n+2) 决策汇总：`decision_bundle.json`（signals/actions/refs）\n+3) 放量门禁：`daily_reports/m16_phase_e_upgrade_report_*.json`、`daily_reports/m17_a_to_b_gate_report_*.json`

## TESTNET 长期目标
- 把依赖预算从“频繁触发 ONLY_REDUCE”收敛为“可控短降级”。\n+- 把内部预算相关事件压到接近 0（尤其是止损与执行兼容性错误）。\n+- 在 exec_samples 与门禁阈值满足后再谈升档与主网切换。
