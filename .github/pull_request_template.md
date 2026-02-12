## 目标与范围

- 模式：只读 / 文档 / 实现 / 线上（无授权不得执行 --apply / ops_pause / 升档）
- 目标：
- 验收标准：

## 变更清单（按模块）

- handoff/oneclick/gate/deploy/core/docs：

## 验证

- 本地测试：
- 文档构建：
- 线上/产物验证（如有）：

## 证据链（三元组）

- OUTPUT_DIR：
- ts_ms：
- gate_report：

## 风险与回滚

- 风险：
- 回滚步骤：

## 交接（给下一位 Trae GPT-5.2）

- 推荐入口：`python -m tools.quantctl handoff prompt --output-dir "$OUTPUT_DIR"`
- 关键字段：`.checks.triage` / `.checks.next_actions[]` / `oneclick_bundle.next`
