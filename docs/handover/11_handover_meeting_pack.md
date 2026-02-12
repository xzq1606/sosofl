# 项目交接会议包（议程 + 产出物 + 24h 验证）

## 0) 现实约束（必须说明）

- 本仓库能提供“可审计交接材料模板 + 以代码/产物为准的事实口径”，但无法替代你们的组织动作（拉会、拉人、填表、签字、设置权限）
- 涉及服务器/账号/证书/备份等“外部事实”，若交接会上未当场补全并留证据，交接就不算完成

## 1) 参会人（建议）

| 角色 | 负责人 | 必须到场 | 需要准备 |
|---|---|---:|---|
| 项目 Owner（交出方） | TBD | 是 | 交接范围、里程碑、风险清单 |
| 交接接收方 Owner | TBD | 是 | 接管目标、验收标准 |
| 策略负责人 | TBD | 是 | 核心策略口径、参数/数据依赖、回测/实盘差异 |
| 工程负责人 | TBD | 是 | 架构/入口/配置、发布与回滚链路 |
| 运维/安全负责人 | TBD | 是 | 账号权限、证书、网络、备份与演练证据 |
| 值班/监控负责人 | TBD | 建议 | 告警策略、SLA、升级路径 |

## 2) 会前材料（参会前必须读完）

- 项目全景图与口径：[09_project_mindmap.md](file:///e:/quant-sosofl/docs/handover/09_project_mindmap.md)
- 服务器事实与验收命令（已有骨架）：[08_server_facts.md](file:///e:/quant-sosofl/docs/handover/08_server_facts.md)
- 服务器资产清单（需要现场补全）：[10_server_asset_inventory.md](file:///e:/quant-sosofl/docs/handover/10_server_asset_inventory.md)
- 运维主手册（真相产物与排障顺序）：[ops_runbook.md](file:///e:/quant-sosofl/docs/ops_runbook.md)
- Phase E 部署与定时任务总览：[server_phase_e_deploy.md](file:///e:/quant-sosofl/docs/server_phase_e_deploy.md)
- Phase E 交接一页全景（唯一裁判口径）：[phase_e_handover_one_pager.md](file:///e:/quant-sosofl/docs/phase_e_handover_one_pager.md)
- Phase E 交接执行手册（SOP + 决策树 + 证据链）：[phase_e_handover_execution_playbook.md](file:///e:/quant-sosofl/docs/phase_e_handover_execution_playbook.md)

## 3) 交接会议议程（建议 120–150 分钟）

### A. 对齐范围（10 分钟）

- 交接的“目标运行形态”：testnet / mainnet dryrun / live（Phase E）
- 明确“交付物定义”：以 `OUTPUT_DIR` 真相产物 + gates 证据链为准

### B. 架构与数据流（20 分钟）

- 入口：`run_executor_loop.py`/`run_executor.py`、`run_daily_pipeline.py`、`tools/*`
- 数据流：execution_plan → executor → OUTPUT_DIR 产物 → gates → daily_reports
- 关键契约：`OUTPUT_DIR`、`env.*`、`configs/profiles/*`、`configs/risk_policies/*`

### C. 核心策略逻辑（20–30 分钟）

- 逐条列出“当前线上/研究中策略”（必须在仓库可定位：`src/strategies/*` 或 `tools/*plan*`）
- 对齐：信号来源、参数来源（配置文件/环境变量）、数据依赖与失效模式

### D. 风险控制与止血（20 分钟）

- 风险模式：NORMAL / ONLY_REDUCE / HALT 的触发条件与证据（`risk_events.jsonl`）
- 止血开关：`tools/ops_pause.py on/off` 的使用边界与责任人
- “gate=GO≠在交易”：`pause_entries` 与 `ONLY_REDUCE` 时是刻意不下新单

### E. 服务器/网络/安全/备份（30–40 分钟）

- 逐行补全并当场验收：服务器资产表（IP/账号/责任人/证书到期/备份与演练）
- 当场执行 3 条命令留证据：`df -h`、`systemctl list-timers --all | grep quant`、证书到期检查命令（如适用）

### F. 运维手册与应急演练（20 分钟）

- 关键服务启停、日志定位、典型故障路径（见交接版 runbook）
- 一次小演练：ONLY_REDUCE → 恢复开仓（仅 testnet 或非交易时段）

### G. 签字确认（10 分钟）

- 逐项打勾并签字：[13_handover_signoff_sheet.md](file:///e:/quant-sosofl/docs/handover/13_handover_signoff_sheet.md)

## 4) 交付物清单（会后必须入库）

1. 项目全景思维导图：[09_project_mindmap.md](file:///e:/quant-sosofl/docs/handover/09_project_mindmap.md)
2. 服务器资产清单：[10_server_asset_inventory.md](file:///e:/quant-sosofl/docs/handover/10_server_asset_inventory.md)
3. 关键服务启停与排障手册：[12_services_startstop_troubleshooting.md](file:///e:/quant-sosofl/docs/handover/12_services_startstop_troubleshooting.md)
4. 交接确认签字表：[13_handover_signoff_sheet.md](file:///e:/quant-sosofl/docs/handover/13_handover_signoff_sheet.md)
5. Phase E 一页全景：[phase_e_handover_one_pager.md](file:///e:/quant-sosofl/docs/phase_e_handover_one_pager.md)
6. Phase E 交接执行手册：[phase_e_handover_execution_playbook.md](file:///e:/quant-sosofl/docs/phase_e_handover_execution_playbook.md)

## 5) 交接后 24h 验证测试（必须留证据）

### 5.1 最小验证（30 分钟内完成）

- 运行环境自检（Linux）：`python -m tools.handover_check --pretty`
- 部署后验收清单：见 [server_deploy_verification_checklist.md](file:///e:/quant-sosofl/docs/server_deploy_verification_checklist.md)
- 告警通道试发：`python -m tools.telegram_notifier --send-test`（不记录 token，仅记录成功截图/返回）

### 5.2 24h 连续性验证（至少覆盖 1 次定时链路）

- 证据要求：提供 24h 时间窗内的以下文件片段/摘要
  - `acceptance_runs/*/production_gate_report.json` 至少新增 1 次（或按你们 timer 周期）
  - `daily_reports/` 至少生成 1 份当日摘要
  - `alerts.jsonl` 无 CRITICAL（或有但已处置闭环）

### 5.3 验证结论落盘

- 把“验证记录”附在签字表的附录区（或单独的 meeting minutes），并在仓库保留只读

## 6) 文档入库与只读权限（操作约定）

- 文档只入 `docs/handover/` 与 `docs/`，禁止散落在 IM/网盘导致版本失控
- 建议在版本库侧配置：
  - `main` 分支保护（必须 PR、必须 review、禁止 force-push）
  - 为交接文档目录设置 CODEOWNERS（接管团队为 owner）
  - 交出方账号改为只读或移除写权限（按你们组织权限体系执行）
