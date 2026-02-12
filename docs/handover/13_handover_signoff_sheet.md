# 交接确认签字表（模板）

本表只用于“交接一次性验收与责任边界确认”，不是让系统日常靠人手工运行。日常运行应由 systemd/supervisor/timer 自动推进，人工只对升级/回滚/止血等高风险动作负责并留痕。

## 0) 基本信息

| 项 | 值 |
|---|---|
| 项目 | quant-sosofl |
| 交接日期 | TBD |
| 交出方 Owner | TBD |
| 接收方 Owner | TBD |
| 生产 OUTPUT_DIR | `/var/lib/quant-sosofl/phase_e_current`（如有变更以现场为准） |
| 生产主机 | `quant-sosofl-server`（详见资产表） |

## 1) 交付物核对（必须全部入库）

| 交付物 | 路径 | 交出方确认 | 接收方确认 |
|---|---|---:|---:|
| 项目全景思维导图 | `docs/handover/09_project_mindmap.md` | [ ] | [ ] |
| 服务器资产清单 | `docs/handover/10_server_asset_inventory.md` | [ ] | [ ] |
| 关键服务启停与排障手册 | `docs/handover/12_services_startstop_troubleshooting.md` | [ ] | [ ] |
| 服务器事实表与验收命令 | `docs/handover/08_server_facts.md` | [ ] | [ ] |
| 运维主手册 | `docs/ops_runbook.md` | [ ] | [ ] |
| Phase E 部署手册 | `docs/server_phase_e_deploy.md` | [ ] | [ ] |
| Phase E 一页全景（唯一裁判口径） | `docs/phase_e_handover_one_pager.md` | [ ] | [ ] |
| Phase E 交接执行手册（SOP + 决策树 + 证据链） | `docs/phase_e_handover_execution_playbook.md` | [ ] | [ ] |

## 2) 权限与安全（不含任何明文密钥）

| 项 | 验收标准 | 交出方确认 | 接收方确认 | 证据位置 |
|---|---|---:|---:|---|
| SSH 访问 | 接收方可按组织规范登录生产主机 | [ ] | [ ] | 会议记录 |
| Secrets 存放 | 密钥不入库；路径与轮换人已登记 | [ ] | [ ] | 资产表第 4 节 |
| 告警通道 | 能试发成功且接收人已登记 | [ ] | [ ] | 会议记录/截图 |
| 证书有效期 | 所有证书到期时间已登记并有续期责任人 | [ ] | [ ] | 资产表第 5 节 |
| 只读权限 | 交出方写权限收敛为只读（按组织权限） | [ ] | [ ] | 权限系统截图 |

## 3) 运行态验收（交接后 24h 内必须完成）

### 3.1 最小验收（当场或 30 分钟内）

| 检查项 | 期望 | 结果 | 证据 |
|---|---|---|---|
| systemd 单元存在 | Phase E 单元可列出 | PASS/FAIL | `systemctl list-timers --all | grep quant-sosofl` |
| 产物推进 | `healthcheck.json.ts_ms` 更新 | PASS/FAIL | 文件片段/截图 |
| Phase E 唯一裁判 | `decision_bundle.json` 存在且可解释 | PASS/FAIL | 文件片段/截图 |
| 交接自检 | `tools.handover_check` PASS | PASS/FAIL | 输出 JSON |
| 告警试发 | `telegram_notifier --send-test` ok | PASS/FAIL | 截图/日志 |

### 3.2 24h 连续性验收（必须覆盖定时链路）

| 检查项 | 期望 | 结果 | 证据 |
|---|---|---|---|
| gate 证据链 | `acceptance_runs/` 至少新增 1 次 | PASS/FAIL | run_id 列表 |
| 日报产物 | `daily_reports/` 生成当日摘要 | PASS/FAIL | 文件路径 |
| 最终口径一致 | `decision_bundle.json` 的 `refs` 可追溯到对应报告 | PASS/FAIL | refs 列表 |
| 告警红线 | 24h 内无未闭环 CRITICAL | PASS/FAIL | alerts 摘要 |

## 4) 未竟事项与风险披露（必须列出）

| 编号 | 描述 | 风险等级 | 责任人 | 计划完成时间 | 备注 |
|---:|---|---|---|---|---|
| 1 | TBD | 高/中/低 | TBD | TBD |  |

## 5) 签字

| 角色 | 姓名 | 签字 | 日期 |
|---|---|---|---|
| 交出方 Owner | TBD |  |  |
| 接收方 Owner | TBD |  |  |
| 运维/安全负责人 | TBD |  |  |
| 策略负责人 | TBD |  |  |
