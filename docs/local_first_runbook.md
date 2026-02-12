# 本地优先运行手册（Windows 高配机当主机）

## 目标

- 在本地完成工程验收与长跑，减少上云成本与“边跑边调”风险
- 将“代理/网络不稳”量化并纳入验收口径
- 保留上云作为可选冗余与最终实盘前验证

## 前置条件

- Python venv 已创建并能运行 `python -m tools.qa_check`
- 你了解 OUTPUT_DIR 会持续写入大量 `.jsonl` 证据链文件
- 建议使用 UPS + 有线网络

## 1) 量化网络质量（直连/代理）

- 运行一次网络探测套件（同时测直连与使用环境代理）：

```powershell
python -m tools.net_probe_suite --attempts 60 --interval-sec 1 --timeout-sec 5
```

- 解读关键指标：
  - `success_rate`：成功率
  - `latency_ms.p95`：95 分位延迟
  - `max_consecutive_failure_sec`：最长连续失败时长

- 常见现象与处理：
  - 如果 `use_env_proxy=false` 全失败，而 `use_env_proxy=true` 正常，说明你本机依赖系统代理/全局代理；保持代理开启，或把代理写入 `HTTP_PROXY/HTTPS_PROXY` 环境变量后再跑在线验收

## 2) 一键本地验收（产物链 + 门禁口径）

```powershell
python -m tools.local_acceptance --mode auto --profile smoke --probe-attempts 60 --probe-interval-sec 1 --probe-timeout-sec 5
```

- 输出目录会生成 `local_acceptance_report.json`，用于复盘与对比
- 若在线探测/私有接口出现 `-1021 Timestamp ... ahead of the server's time`，优先检查本机时间是否漂移（建议开启 Windows 自动时间同步），其次再排查代理/网络抖动

## 2.5) 在线 smoke（Testnet）

```powershell
python -m tools.production_gate --profile online_smoke
```

- 这是“最小在线门禁”：会在 Testnet 下执行关键 gate（包含 M10 健康检查），用于快速验证时间偏移、连通性与私有 API 探测链路
- 若缺少 Testnet API Key/Secret，会直接 NO-GO；可用 BINANCE_SECRETS_FILE 指向一个 JSON（格式参考 `docs/binance_secrets.example.json`）
- 如遇 `-1022 Signature for this request is not valid`，优先确认你拿的是“合约测试网（UM Futures）”密钥，并可显式设置 `BINANCE_TESTNET_BASE_URL`（默认 `https://testnet.binancefuture.com`；若你用的是 demo 环境密钥，则改成对应 base_url）

## 3) 本地长跑替身（2h/24h）

- 先跑 2h（默认即 2h），观察报告与文件增长：

```powershell
$out = "$env:TEMP\\qs_local_longrun"
python -m tools.local_longrun --output-dir $out --duration-sec 7200 --tick-sec 5 --max-jsonl-mb 200 --symbols 20
```

- 24h（仅在 2h 稳定后再跑）：

```powershell
$out = "$env:TEMP\\qs_local_longrun_24h"
python -m tools.local_longrun --output-dir $out --duration-sec 86400 --tick-sec 5 --max-jsonl-mb 200 --symbols 50
```

- 关键验收点：
  - `local_longrun_report.json` 中 `sizes_bytes` 是否在预期范围
  - `local_longrun_report.json` 中 `total_pnl/total_fees/total_funding/final_positions` 是否能随时间变化（用于验证监控指标链路）
  - 是否出现频繁轮转（说明写盘压力过大，需要降频或压缩/轮转策略）

## 4) 本地 24x7 运行建议（把本机当服务器）

- 运行账号：使用专门账号或服务方式启动，避免用户注销导致进程退出
- 自动恢复：使用 Windows 任务计划设置“开机启动 + 失败重试”
- 输出目录：建议放到 SSD 的固定目录，并定期归档压缩
- 远程运维：优先使用 VPN/零信任，不建议直接暴露高危端口
- 备份策略：定期备份 `/etc/quant-sosofl/env` 等同类配置（本地可用 `.env` 文件替代）以及 reports 目录的关键产物

## 5) 什么时候再上云

- 你需要：无人值守更高可用、异地冗余、实盘放量
- 你要验证：云盘 IOPS 节流行为、长时间公网抖动、重启恢复
