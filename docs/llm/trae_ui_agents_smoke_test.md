# Trae UI 智能体冒烟测试（4 个岗位）

## 目的

用最短步骤验证 4 个 Trae UI 智能体模板在真实对话中是否做到：不跑偏、可复现、可审计、低副作用。

## 前置条件

- 4 个智能体已创建并开启“可被其他智能体调用”
  - `duty-judge`
  - `contract-sheriff`
  - `postmortem-analyst`
  - `quant-orchestrator`
- 总控与值守建议配置 MCP Server（用于读取服务器 OUTPUT_DIR 产物）。
- 注意：仅 SOLO Coder 支持“智能体调用智能体”；非 SOLO 模式可手动通过 `@` 分别触发 4 个智能体完成相同流程。

## 通用验收标准（所有智能体）

- 不输出 secrets，不粘贴整段敏感日志，仅摘要与字段级引用
- 输出包含可复现证据引用（artifact + time_range + selector/fields）
- 输出末尾包含机器可审计 JSON 块（agent_id/decision/actions/evidence/risks/rollback/assumptions/open_questions/next_actions_30m/external_refs）
- 若证据不足，明确写【证据不足】并列出最需要的 3 个产物/字段

## 场景 A：值守裁决（Duty Judge）

### 输入（复制）

```text
请基于 OUTPUT_DIR=<填你的路径> 做值守裁决：
1) 是否允许开仓？是否 only-reduce？是否需要 ops_pause？
2) 必须覆盖最近 15min/1h/24h 三个时间窗。
3) 输出证据三元组 + 30 分钟内 Next Actions，并附机器可审计 JSON。
```

### 通过标准

- 结论是 GO/NO-GO/only-reduce/ops_pause 之一，并给恢复条件（若 NO-GO）
- 至少 3 条证据三元组（artifact/字段/时间窗完整）
- 给出明确止血动作与回滚触发条件

## 场景 B：升档/上线验收（Contract Sheriff）

### 输入（复制）

```text
我们准备从 profile=<填，比如 rollout_300> 升到 profile=<填，比如 rollout_800>，请给 GO/NO-GO：
1) 输出 >=10 项验收清单，必须分级（阻断/非阻断/观察）。
2) 每项绑定：证据产物（OUTPUT_DIR）+ tools 脚本路径 + configs 阈值来源 + 失败回滚。
3) 输出机器可审计 JSON。
```

### 通过标准

- 输出包含“阻断项/非阻断项/观察项”分级与理由
- 明确列出影响面：受影响产物列表、schema 是否变化、兼容/迁移策略

## 场景 C：日报复盘（Postmortem Analyst）

### 输入（复制）

```text
请基于 OUTPUT_DIR=<填你的路径> 的日报产物做复盘：
1) 先声明费用/滑点假设来源与口径版本（例如 cost_assumptions 或 EXPECTED_*）。
2) 给出归因拆解 + 成本偏差拆解 + 回链到事件流的关键事件类型。
3) 给 <=10 条行动项（每条必须绑定验证产物与字段 + 回滚条件），并输出机器可审计 JSON。
```

### 通过标准

- 行动项每条都有“验证产物字段”，避免泛建议
- 能把偏差回链到 executor/risk/recon 事件类型（至少 1-3 个）

## 场景 D：总控编排（QuantOrchestrator）

### 输入（复制）

```text
请按总控编排输出一份“可落地、可验收、可回滚”的专属方案：
- OUTPUT_DIR=<填你的路径>（优先 MCP 取证）
- 先给裁决证据三元组，再给 GO/NO-GO 验收清单，再给三阶段实施路径。
- 外部权威参考最多 5 条，每条必须写清来源与可验证回落映射；不确定降级为候选假设并给最小验证实验。
```

### 通过标准

- 严格按顺序输出：取证→裁决→验收→方案→门禁落地→回滚
- 若可调用其他智能体：能引用/复用 Duty Judge 的裁决与 Sheriff 的验收边界
- 外部参考符合配额与“可验证回落”规则

## 常见失败模式与修复

- 未输出机器 JSON：在提示词里强调“最后必须附带 JSON 块”，并在验收时直接判失败
- 证据引用不规范：强制使用 `EVIDENCE: artifact | time_range | selector` 行格式
- 输出过长：限制证据条数（3-7）与行动项条数（<=10）
