---
name: "quant-binance"
description: "处理 Binance 对接（签名/限频/时间戳/错误分类/探针）。当用户改交易接口或遇到 -1021 等错误时调用。"
---

# Quant Binance（交易所对接）

## 何时调用

- 需要新增/修改 Binance 交易接口调用、签名参数或下单策略
- 遇到常见错误码（如时间戳、权限、限频、参数不合法）需要定位与兜底
- 需要做“上线前连通性/私有 API 自检”

## 你需要提供

- 运行环境：testnet 或 mainnet；spot 或 futures
- 失败的错误码与返回体（脱敏后）
- 相关配置/Secrets 使用方式（只给文件路径与字段名，不要给真实值）

## 优先使用的仓库能力

- 连通性与策略：`tools/binance_connectivity_check.py`、`tools/binance_call_policy.py`
- 私有 API 探针：`tools/binance_private_probe.py`
- 错误分类：`tools/binance_error_classify.py`

## 实施要点

- 处理时间戳漂移：先取 serverTime 估算偏移，后续请求统一修正时间戳
- 处理限频：按调用策略做节流与退避，避免放大故障
- 处理幂等：对“重复下单/重复撤单”场景给出安全策略与日志留痕

## 投产前必查清单（外部契约）

- USDⓈ-M Futures General Info（base/testnet url、HTTP 状态码与错误处理建议）
- Derivatives Change Log（筛选 USDⓈ-M Futures 小节）
- Futures API Updates / API Updates 公告
- binance-futures-connector-python Releases / CHANGELOG（SDK 端点增删与破坏性变更）

关键要点（需要落地到你们的重试/幂等/验证流程）：

- testnet REST base url：`https://demo-fapi.binance.com`
- 429（限频）后继续打会触发 418（IP auto-ban），必须退避
- 503 的 “execution status unknown” 场景不要当成失败：应先用查询/WS 侧确认，避免重复下单
- -1008（系统级保护）强调 reduce-only/close-position 订单豁免，止血类请求应优先放行

## 输出格式

- 结论摘要：问题类型、影响面、是否需要止血
- 修复动作：配置/代码/运维三类分别给出最小改动
- 验证步骤：至少 1 条可复现的自检命令或回放方式

## 安全约束

- 严禁打印 API Key/Secret/签名串；必要时只打印请求摘要与脱敏字段

## 参考

- `docs/ops_runbook.md`（官方对齐链接清单 + 运维排障）
- `docs/prod_profit_rollout.md`（投产前官方对齐与 canary）
- `docs/binance_change_watch.md`（变更监控与触发规则）
