# 文档模板（标准）

## GPT-5.2 快速上手（交接默认读者）

- 一键值守（text）：`python -m tools.oneclick_bundle --output-dir "$OUTPUT_DIR" --format text --timeout-sec 60`
- 一键值守（json）：`python -m tools.oneclick_bundle --output-dir "$OUTPUT_DIR" --format json --timeout-sec 60 > oneclick_bundle.json`
- 连续性体检（只读）：`python -m tools.phase_e_continuity_check --output-dir "$OUTPUT_DIR" --window-minutes 180 --max-gate-age-sec 3600 --max-events-age-sec 900`

推荐只读关键字段（避免被日志噪音淹没）：
- `oneclick_bundle.json`: `.verdict .action .blockers .evidence .continuity .decision_bundle.signals .decision_bundle.refs`
- `phase_e_continuity_report.json`: `.ok .issues[].code .suggested_actions[]`
- 交接自检：`python -m tools.handover_check --output-dir "$OUTPUT_DIR" --pretty`（报告中会包含 oneclick_bundle 摘要与 next）
 - 交接自检关键字段：`.checks.triage .checks.next_actions[]`（把“现在该做什么”结构化）
 - 交接自检落盘留痕：`python -m tools.handover_check --output-dir "$OUTPUT_DIR" --write-default --pretty`（写入 `$OUTPUT_DIR/evidence/handover/`）
- 一键交接提示词（复制到新会话）：`python -m tools.quantctl handoff prompt --output-dir "$OUTPUT_DIR"`

## 元信息

- 文档编号：
- 文档名称：
- 版本号：
- 最后更新：YYYY-MM-DD
- 适用范围：开发/测试/生产
- 仓库版本：git=<commit_sha>；build_info（如适用）=OUTPUT_DIR/build_info.json
- 维护人/交接人：TBD

## 目的

（说明这份文档要解决什么问题）

## 读者

（面向谁：开发/运维/测试/产品）

## 正文

（按主题分段）

## 变更记录

| 日期 | 版本 | 变更人 | 说明 |
|---|---:|---|---|
| YYYY-MM-DD | v0.1 | TBD | 初始化 |
