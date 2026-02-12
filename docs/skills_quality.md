# Skills 质量准则（不拖后腿）

目标：Skills 不是“额外文档负担”，而是可复用的、可验证的运行手册与工程规范。

## 1. 来自业界的核心原则（摘要）

- 渐进披露：SKILL.md 只放“决策与流程骨架”，细节放到同目录的参考文件（需要时再读取），避免把上下文撑爆
- 描述即路由：frontmatter 的 description 要同时包含“做什么”与“何时调用”，否则模型无法稳定命中
- 明确输入输出：至少包含“何时调用 / 你需要提供 / 输出格式(交付内容)”三段，减少来回追问
- 避免副作用：除非明确声明且用户授权，否则不要在技能里暗示写文件/改配置/触发线上动作

参考：

- https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills
- https://code.claude.com/docs/en/skills
- https://support.claude.com/en/articles/12512198-how-to-create-custom-skills

## 2. 反模式（会拖项目后腿）

- SKILL.md 太长：把所有细节都塞进去，导致上下文膨胀、命中后反而变慢
- 描述不含触发条件：只写“做什么”，不写“何时用”，导致自动/手动调用都不稳定
- 写死环境：把公网 IP、绝对路径、私钥位置、组织内部细节写死到技能内容
- 输出不规范：不给结论摘要与验证步骤，导致每次调用都要重新“对齐口径”

## 3. 本仓库的技能规范（建议强制）

- Frontmatter：只使用 name/description 两项；description ≤ 200 字符
- 结构段落：必须包含 `## 何时调用`，建议包含 `## 你需要提供` 与 `## 输出格式`（或 `## 交付内容`）
- 交付要求：每次调用应至少产出 1 条可复现验证方式（命令或产物检查）
- 安全约束：不得要求用户提供真实 secrets；只能引用“文件路径 + 字段名”

## 4. 自动检查与回归

- 校验：`python tools/skills_check.py`
- 回归门禁：`python -m tools.qa_check` 会包含 skills_check

如需更严格门槛，可在 CI/本地把 skills_check 的 warnings 也视为失败（建议后续按团队节奏再开启）。

