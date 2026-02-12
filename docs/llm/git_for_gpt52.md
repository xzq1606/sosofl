---
title: Git for Trae GPT-5.2
---

# Git for Trae GPT-5.2（面向模型的仓库使用法）

目标：让 Trae GPT-5.2 只看少量固定入口就能理解变更、验证结果与交接内容。

## 1) 必读入口（优先级）

- PR 模板（输出契约）：`.github/pull_request_template.md`
- Git 规范（避免噪音）：`docs/git_hygiene.md`
- GPT-5.2 作业手册：`docs/llm/trae_gpt52_max_playbook.md`
- 一键交接提示词：`python -m tools.quantctl handoff prompt --output-dir "$OUTPUT_DIR"`

## 2) 变更最小单元（模型友好）

- 一次提交只做一件事：一个入口/一个契约/一个门禁/一个修复点
- 提交信息尽量带前缀：`handoff:` / `oneclick:` / `gate:` / `deploy:` / `docs:` / `core:`
- 验证与证据必须可追溯：绑定到测试/产物路径/门禁报告

## 3) 避免模型误判的常见坑

- 不要把 `reports/`、`logs/`、`secrets/` 加进版本库（见 `.gitignore`）
- 大规模行尾/格式化必须单独提交（避免“全仓噪音 diff”）
- 同时改代码与文档时：优先保证入口文档与交接模板同步更新
