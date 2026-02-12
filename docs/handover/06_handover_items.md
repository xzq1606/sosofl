# 交接清单与未竟事项（quant-sosofl）

## 元信息

- 文档编号：HANDOVER-06
- 文档名称：交接清单与未竟事项
- 版本号：v1.0
- 最后更新：2026-01-19
- 适用范围：交接/运维/持续迭代
- 仓库版本：git=821efde6c3a90d07116bde852546537b41e77aef
- 维护人/交接人：TBD

## 1. 未完成任务清单（建议优先级）

| 优先级 | 事项 | 目的 | 建议负责人 | 状态 |
|---:|---|---|---|---|
| P0 | M14 阈值定标（归因覆盖率/费用偏差/滑点偏差） | 放量前把“可解释 + 成本一致性”固化为门槛 | TBD | 未开始 |
| P0 | 完成一次交接演练（判定→止血→恢复） | 确保接手同学能独立闭环 | TBD | 未开始 |
| P1 | 建立最小性能基线（executor loop 耗时/限频退避/日志增长） | 24×7 稳定运行与容量规划 | TBD | 未开始 |
| P1 | 归因覆盖率告警阈值与告警通道联动 | 发现数据断档/口径漂移 | TBD | 未开始 |
| P2 | RepoWiki 内容与 docs/ 对齐（定期同步） | 降低文档分叉成本 | TBD | 未开始 |

## 1.1 完成定义与证据链（交接签字用）

### P0-1：M14 阈值定标

- 完成定义：\n
  - `configs/m14_acceptance.json` 的阈值已确定并入库（至少定义 window_days/min_days_covered/min_sum_net_income）\n
  - 若启用归因/成本偏差门槛：明确是否启用以及阈值（不允许“口头约定”）\n
  - 在会议纪要中附上最近窗口内的 PASS/FAIL 证据（截图或字段摘录）
- 证据链：\n
  - 配置：`configs/m14_acceptance.json`\n
  - 事实源：`OUTPUT_DIR/live_pnl_daily.csv`、`OUTPUT_DIR/daily_attribution.json`、`OUTPUT_DIR/cost_deviation_report.json`\n
  - 定标证据：`OUTPUT_DIR/m14_calibration_report.json`、`OUTPUT_DIR/m14_calibration_evidence.md`\n
  - 参考指南：`docs/handover/14_phase_e_m14_calibration_guide.md`

### P0-2：交接演练（不需要真实下单）

- 完成定义：接手团队能独立完成“读最终口径 → ops_pause on → ops_pause off”，并留存证据
- 证据链：\n
  - 最终口径：`OUTPUT_DIR/decision_bundle.json`\n
  - 止血开关：`OUTPUT_DIR/ops_state.json`\n
  - 演练模板：`docs/handover/15_phase_e_handover_drill_template.md`

### P1-1：最小性能基线

- 完成定义：形成 1 份“性能基线记录”（至少包含 executor loop 周期、日志增长速率、限频退避计数的观察窗口）\n
- 证据链：\n
  - `systemctl status quant-sosofl-phasee-executor-loop.service`（或对应 supervisor）\n
  - `OUTPUT_DIR/executor_events.jsonl`（时间推进）\n
  - `OUTPUT_DIR/alerts.jsonl`（限频/系统类告警）

### P1-2：归因覆盖率告警联动

- 完成定义：当归因覆盖率低于阈值时能写入 alerts（或推送到告警通道）并能在日报中解释\n
- 证据链：\n
  - `OUTPUT_DIR/daily_attribution.json`（覆盖率字段/可计算字段）\n
  - `OUTPUT_DIR/daily_status.json`（引用 attribution）\n
  - `OUTPUT_DIR/alerts.jsonl`（告警落盘）

## 2. 待解决问题跟踪表（模板）

| ID | 日期 | 现象 | 影响 | 定位线索（产物） | 临时处置 | 根因 | 修复方案 | Owner | 状态 |
|---|---|---|---|---|---|---|---|---|---|
| ISSUE-001 | YYYY-MM-DD | TBD | TBD | healthcheck / recon / risk / executor_events | TBD | TBD | TBD | TBD | OPEN |

## 3. 项目联系人列表（模板）

| 角色 | 姓名 | 联系方式 | 备注 |
|---|---|---|---|
| 交接负责人 | TBD | TBD | 交接窗口期内响应 |
| 运维负责人 | TBD | TBD | 线上故障止血 |
| 策略负责人 | TBD | TBD | 选币/策略迭代 |
| 测试负责人 | TBD | TBD | 门禁/回归 |

## 4. 相关系统账号与权限说明（不含任何密钥）

原则：账号/密钥不得出现在仓库与文档中；只记录“在哪里配置、需要什么权限、谁持有”。

- 服务器账号
  - 登录：`root@quant-sosofl-server`（推荐用 SSH Host alias / 固定公网 IP / 域名，避免公网 IP 变动导致脚本失效；按组织安全规范交接 SSH key 管理权）
  - 项目目录：`/opt/quant-sosofl`
- 环境变量与 secrets
  - 文件：`/etc/quant-sosofl/env`（由运维保管；不得提交仓库）
  - Binance API：需要 UMFutures 权限（testnet/prod 分离），具体由组织安全系统分发
- 告警通道（可选）
  - Telegram/Webhook/ServerChan：仅记录渠道类型与启用方式，token 由安全系统管理

## 5. 交接确认项（建议签字/确认）

- [ ] 接手同学已能独立跑 `python -m tools.handover_check --run-production-gate-smoke --pretty`
- [ ] 接手同学已完成一次 `ops_pause on/off` 演练并恢复 NORMAL
- [ ] 接手同学已理解 OUTPUT_DIR 契约与回滚机制
- [ ] 接手同学已知晓“真相文件”路径与排障顺序（health → recon → risk → events）
- [ ] 接手同学已理解 Phase E 唯一裁判：`decision_bundle.json`（并能通过 `refs` 追溯证据链）

## 变更记录

| 日期 | 版本 | 变更人 | 说明 |
|---|---:|---|---|
| 2026-01-19 | v1.0 | SOSOFL | 初始化交接版 |
