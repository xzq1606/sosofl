# Binance 合约侧变更监控（USDⓈ-M Futures）

## 目的

把外部契约（交易所 API/限流/错误码/签名规则/SDK 行为）的变化，规范化为“触发门禁与演练的输入”，避免线上被动故障。

## 权威来源（建议每周巡检；上线前必查）

- USDⓈ-M Futures General Info：https://developers.binance.com/docs/derivatives/usds-margined-futures/general-info
- Derivatives Change Log：https://developers.binance.com/docs/derivatives/change-log
- Futures API Updates 公告（示例页）：https://www.binance.com/en/support/announcement/binance-futures-api-updates-2024-10-30-37f316ef883f4f739ba2cc821a3002fb
- API Updates 分类页：https://www.binance.com/en-IN/support/announcement/api-updates?c=51&navId=51
- binance-futures-connector-python Releases：https://github.com/binance/binance-futures-connector-python/releases
- binance-futures-connector-python CHANGELOG：https://raw.githubusercontent.com/binance/binance-futures-connector-python/main/CHANGELOG.md

## 变更触发规则（从轻到重）

### 触发：分钟级回归（必做）

触发条件：
- 任何你们代码变更（含配置/策略/风控/执行）
- SDK 升级或依赖升级

动作：
- `scripts/run_release_pipeline.ps1 -Stage quick -Profile smoke`

### 触发：smoke 预检（建议）

触发条件：
- Change Log / 公告涉及：错误码、限流、签名、字段变化
- 你们发现偶发 `snapshot_stale_ms`、对账波动、下单失败

动作：
- `scripts/run_release_pipeline.ps1 -Stage smoke -Profile smoke`

### 触发：2h/3h soak（强烈建议）

触发条件：
- 交易所发布“破坏性变更”或新增强限制（限流/订单频率/参数要求）
- 你们更改了：请求频率、重试策略、下单/撤单逻辑、风控规则

动作：
- `scripts/run_release_pipeline.ps1 -Stage 2h -Profile prod`
- 或 `scripts/run_release_pipeline.ps1 -Stage 3h -Profile prod_strict`

### 触发：24h soak（上线/放量前必做）

触发条件：
- 上线前、放量前、或经历了交易所较大升级窗口

动作：
- `scripts/run_release_pipeline.ps1 -Stage 24h -Profile prod_strict`

## 与项目的直接对齐点（检查清单）

- recvWindow/时间戳：交易所建议使用较小的 recvWindow（默认 5000ms，建议不超过 5000ms），时间窗不匹配会导致请求被拒绝 [web_search_result 2](https://developers.binance.com/docs/derivatives/usds-margined-futures/general-info)。
- 限流与权重：若公告/文档调整限流，优先验证你们 loop 的请求节奏，避免导致“进程未死但产物停更”的灰故障。
- 新字段/返回结构：对齐后必须跑 smoke 与 2h soak，确保 healthcheck/对账/风控事件落盘结构不被破坏。

