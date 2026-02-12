# 运行部署文档（quant-sosofl）

## 元信息

- 文档编号：HANDOVER-04
- 文档名称：运行部署与运维
- 版本号：v1.0
- 最后更新：2026-01-19
- 适用范围：生产（Linux/systemd）为主
- 仓库版本：git=821efde6c3a90d07116bde852546537b41e77aef
- 维护人/交接人：TBD

## 1. 生产环境部署步骤（Linux/systemd）

### 1.1 服务器前置条件

- OS：Linux（支持 systemd）
- 目录：`/opt/quant-sosofl`
- 产物目录：`/var/lib/quant-sosofl`（生产固定）
- env 文件：`/etc/quant-sosofl/env`（不入库）

### 1.2 一键部署（可回滚）

在服务器上以 root 执行：

```bash
sudo bash /opt/quant-sosofl/deploy/bootstrap/bootstrap_linux.sh
```

说明：
- 脚本会备份 env 与 systemd units/timers，失败自动回滚
- 会生成 `build_info.json` 并同步到 `OUTPUT_DIR/build_info.json`

详细说明见：[deploy/bootstrap/README.md](file:///e:/quant-sosofl/deploy/bootstrap/README.md)

## 2. 服务器配置要求（建议）

- 磁盘：保证 `OUTPUT_DIR` 有足够空间（事件/快照为持续增长文件，需轮转与保留策略）
- 时间同步：NTP/chrony（时间漂移会触发门禁 NO-GO）
- 网络：对 Binance API 的出入站稳定性（限频/超时会触发 ONLY_REDUCE/HALT）

## 3. 启动/停止脚本说明

- systemd unit：`deploy/systemd/quant-sosofl-supervisor.service`
- 启动：`sudo systemctl start quant-sosofl-supervisor.service`
- 停止：`sudo systemctl stop quant-sosofl-supervisor.service`
- 状态：`sudo systemctl status quant-sosofl-supervisor.service`
- 日志：`sudo journalctl -u quant-sosofl-supervisor.service -n 200 --no-pager`

Windows 环境入口（脚本）：见 `scripts/`，例如 `scripts/run_supervisor.ps1`、`scripts/start_testnet_live.ps1`。

## 4. 监控与日志配置

- 告警产物：`alerts.jsonl`
- 日报：`daily_status.json` / `daily_status_simple.md`
- 日志轮转：`deploy/logrotate/quant-sosofl`
- 紧急轮转：`python tools/emergency_rotate_events.py`

建议交接前跑一次交接自检：

```bash
python -m tools.handover_check --pretty
python -m tools.handover_check --run-production-gate-smoke --pretty
```

## 变更记录

| 日期 | 版本 | 变更人 | 说明 |
|---|---:|---|---|
| 2026-01-19 | v1.0 | SOSOFL | 初始化交接版 |

