# LLM 快速上手（给 Trae / GPT-5.2）

目标：让模型在最少上下文里，快速定位“入口脚本、配置、产物契约、排障顺序”，并能安全地提出改动与验证方案。

## 1) 先记住两条硬约束

- 唯一真相目录：`OUTPUT_DIR`
- 唯一裁判口径：`decision_bundle.json`（结论必须可由 `refs` 打开证据）

交接默认读者是下一个 Trae GPT-5.2 会话：
- 交接模板（含快速上手命令与推荐读取字段）：`docs/handover/_template.md`
 - action 协议（suggested_actions 与 next 的字段契约）：`tools/action_protocol.py`
  - action 枚举：`SuggestedActionName` / `NextActionKind`（避免散落硬编码字符串）
  - 映射规则：oneclick 的 continuity override 会按 `suggested_to_next_kind()` 自动生成 `next`（新增动作只需扩映射表）

补充发布契约（同等硬约束）：

- 本地验证通过后部署到服务器，服务器必须与本地 release 一致；不一致属于发布事故，按服务器验收协议处理

## 2) 系统全景（模块 → 入口 → 产物）

- Pipeline（生成计划）
  - 入口：`run_daily_pipeline.py`
  - 输出：`execution_plan_YYYYMMDD.csv`、`runs/<run_id>/manifest.json`
- Executor（执行计划）
  - 入口：`run_executor_loop.py` / `run_executor.py`
  - 输出：`healthcheck.json`、`executor_events.jsonl`、`risk_events.jsonl`、`reconciliation_report.jsonl`
- Gates / Phase E（裁判与放量）
  - 入口：`tools/fast_gate.py`、`tools/production_gate.py`、`tools/phase_e_pipeline_controller.py`
  - 输出：`decision_bundle.json`、`acceptance_runs/<run_id>/*`
- Ops（止血/开关）
  - 入口：`tools/ops_pause.py`
  - 输出：`ops_state.json`（或对应 state dir 里的状态文件）

## 3) 问题排查顺序（建议固定）

1) 先看 `healthcheck.json` 是否更新（是否在跑）  
2) 再看 `decision_bundle.json` 的 `decision/action/reasons/refs`（结论与证据）  
3) 再看事件流：`executor_events.jsonl` / `risk_events.jsonl` / `reconciliation_report.jsonl`  
4) 最后才看日志（因为日志不一定是“裁判口径”）

## 3.1 最省心的一条命令（建议默认入口）

当用户说“只看结论/给我能贴群的输出”时，优先使用一键汇总（A：极简 + 建议）：

```bash
python -m tools.quantctl oneclick bundle --output-dir $OUTPUT_DIR
```

模型只看下一步动作时，优先读 oneclick 的结构化字段（比解析文本更稳）：
- `oneclick_bundle.json`: `.next.kind .next.source .next.params .next.line`

## 4) 给模型的提问模板（减少来回）

建议把问题按以下结构组织给模型（复制即可）：

- 目标：我想让系统【生成计划 / 执行 / 放量 / 止血 / 修复 bug】
- 环境：Windows / Linux，profile=xxx，是否 offline（binance-offline）
- 证据：贴 `decision_bundle.json`（或关键字段）+ 相关 refs 指向的 1-2 份报告路径
- 现象：哪一个产物缺失/不更新/异常值
- 约束：不能改口径/不能影响线上/必须保持 OUTPUT_DIR 契约

## 5) 变更与验收的最低门槛

- 不输出任何 secrets（key/token/chat_id 等），只引用模板文件路径与字段名
- 改动后必须跑：`python -m tools.qa_check`
- qa_check 会检查“改代码是否同步更新 docs”（DOCS_SYNC_CHECK）；如需强制失败：`DOCS_SYNC_STRICT=1 python -m tools.qa_check`
- 文档改动必须满足：`python tools/docs_qa_check.py`

服务器落地验收（发布后必跑，单报告）：

```bash
python -m tools.quantctl server acceptance --repo-dir /opt/quant-sosofl --sha256sum /opt/quant-sosofl/sha256sum.txt --run-production-gate --continuity-write-alert
```

相关约定详见：

- Evidence：`docs/evidence/decision_bundle_and_refs.md`
- Facts：`docs/facts/snapshot_contract.md`
- 产物索引：`docs/artifacts/index.md`
- 术语表：`docs/glossary.md`
- 命令安全矩阵：`docs/llm/command_safety_matrix.md`
