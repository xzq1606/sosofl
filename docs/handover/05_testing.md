# 测试文档（quant-sosofl）

## 元信息

- 文档编号：HANDOVER-05
- 文档名称：测试与质量保障
- 版本号：v1.0
- 最后更新：2026-01-19
- 适用范围：开发/测试/生产（发布前自证）
- 仓库版本：git=821efde6c3a90d07116bde852546537b41e77aef
- 维护人/交接人：TBD

## 1. 测试用例清单（概览）

单元测试位于 `tests/`，覆盖重点合约：

- OUTPUT_DIR/LOCK_DIR 契约与严格模式
- executor loop 时间节奏
- 日报/归因/成本偏差产物生成
- 执行计划选择逻辑

（详见 `tests/test_*.py` 文件）

## 2. 自动化测试执行方法

推荐统一入口：

```bash
python -m tools.qa_check
```

也可直接跑 unittest：

```bash
python -m unittest -q
```

## 3. 已知问题与解决方案（运维视角）

常见故障与恢复路径见：

- [ops_runbook.md](file:///e:/quant-sosofl/docs/ops_runbook.md)
- [handover_checklist.md](file:///e:/quant-sosofl/docs/handover_checklist.md)

典型类型：

- `Risk halt: recon_error`：先看 `healthcheck.json` 再看 `reconciliation_report.jsonl` → `risk_events.jsonl` → `executor_events.jsonl`
- ONLY_REDUCE 长时间不恢复：优先检查演练变量与 `ops_pause` 状态

## 4. 性能测试报告

当前仓库未沉淀“正式压测报告”（需结合目标频率、标的数量、执行计划规模与交易所限频策略制定）。

建议交接后补齐的最小性能基线：

- executor 单次 loop 在无下单时的平均耗时与 P95
- 下单/撤单压力下的限频行为（429/418 等）与退避策略效果
- `executor_events.jsonl` 与快照文件增长速率、轮转/保留策略验证

## 变更记录

| 日期 | 版本 | 变更人 | 说明 |
|---|---:|---|---|
| 2026-01-19 | v1.0 | SOSOFL | 初始化交接版 |

