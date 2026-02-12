# Git Hygiene

目标：减少无关 diff 噪音（日志/产物/行尾），让每次改动可审计、可回滚、可 review。

## 0) 面向 Trae GPT-5.2 的 Git 契约

目标：让接手者（人或模型）不用“到处翻仓库”，只看少量固定入口就能理解变更、验证结果与下一步。

- 拆分原则：一次提交只做一件“可描述的事”（一个模块/一个契约/一个门禁），不要把 docs+代码+部署+大规模重排混在一起。
- 描述原则：每个提交/PR 都必须能回答三件事：改了什么、为什么改、怎么验证（并指向证据产物/门禁报告）。
- 入口原则：凡新增/调整“一键入口/契约”，必须同步更新 docs（至少 1 个入口文档）与交接材料（recent_changes 或 handover 模板）。

推荐的提交前缀（便于模型按主题快速聚类）：

- `handoff:` 交接系统（handover_check/handoff_prompt/recent_changes）
- `oneclick:` 一键值守（status/conclude/resume/bundle/execute）
- `gate:` 门禁/验收（fast_gate/production_gate/phasee gates）
- `docs:` 文档与 runbook（不改行为）
- `deploy:` systemd/脚本/发布链路
- `core:` 执行/风控/策略核心逻辑

## 1) 不把运行产物进版本库

- 日志、reports、打包产物（tgz/tar/pdf）、临时文件不应进入 Git。
- 如果某类产物之前误被纳入 Git，需要用 `git rm --cached` 从索引移除；仅改 `.gitignore` 不会生效。

## 2) 统一行尾（避免 CRLF/LF “全仓噪音 diff”）

仓库提供：

- `.gitattributes`：统一文本文件以 `LF` 保存到仓库（Windows 本地也能正常工作）
- `.editorconfig`：编辑器侧默认用 `LF` 写盘，减少“打开即改”风险

建议策略：

- 将“行尾规范化”作为单独提交（不要和业务逻辑混在一个提交里）
- 如需一次性规范化：`git add --renormalize .`（会产生大量变更，务必单独 commit）
- Windows 建议：将 `core.autocrlf` 设为 `false`，以仓库内 `.gitattributes` 为准

## 3) blame 保护（忽略批量格式化提交）

- 仓库根目录维护 `.git-blame-ignore-revs`（只记录需要忽略的提交哈希）
- 本机建议配置：`git config blame.ignoreRevsFile .git-blame-ignore-revs`

## 4) 常用检查命令

- 看真实改动文件（限定范围，避免被噪音淹没）：`git diff --name-only -- tools tests docs configs`
- 找到误跟踪的产物：`git ls-files logs`、`git ls-files "*.tgz"`、`git ls-files "*.pdf"`

## 5) commit 前门禁（推荐）

- 安装：`python -m pip install -r requirements-dev.txt`
- 启用：`pre-commit install`
- 全量跑一次（首次启用建议跑）：`pre-commit run --all-files`

## 6) PR 输出契约（推荐）

建议在 PR 描述中固定包含以下字段（便于 Trae GPT-5.2 快速接手）：

- 目标/范围（只读/文档/实现/线上）
- 变更清单（文件路径分组）
- 验证（pytest/qa_check/mkdocs/docs_sync_check 等）
- 证据链（OUTPUT_DIR 路径 + ts_ms + gate report）
- 风险与回滚（撤销步骤与影响范围）
