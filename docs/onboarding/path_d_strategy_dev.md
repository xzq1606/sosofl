# D. 策略开发与安全改动（从改代码到验收）

目标：让接手团队能安全地做“小改动”，并用测试与门禁证明改动没有破坏产线。

## 代码位置与基本规则

- 策略代码：`src/strategies/`
- 门禁/运维工具：`tools/`
- 配置：`configs/`（profiles、risk_policies、gate policy）

项目约定（必须遵守）：

- 产物全部写入 `OUTPUT_DIR`，禁止硬编码 `reports/`
- 不在日志/文档中输出任何 secrets（API key/token/chat_id 等）
- 合并前最低要求：`python -m tools.qa_check` 通过

## 一次“安全小改动”的推荐流程

1) 选一个最小变更：例如新增一个产物字段/新增一个策略参数默认值/修正一个边界判断  
2) 在 `tests/` 中补一个能失败的用例（先红后绿）  
3) 本地跑 `python -m tools.qa_check`，并跑一次相关的工具脚本验证产物口径  
4) 确认不会影响 Phase E 裁判口径：不改动 `decision_bundle.json` 的字段语义与 refs 约定

## 你需要写清楚的两件事（写在变更说明里）

- 影响面：哪些工具/产物/门禁会受影响（入口脚本 + 产物名）  
- 回滚点：如果线上异常，怎么快速回到安全态（只做最小动作）
