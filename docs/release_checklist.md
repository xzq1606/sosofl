# 发布检查清单（本地→Testnet→实盘灰度）

## 0) 安全与环境

- 系统时间同步开启（Windows 自动时间同步），并确认不会长期漂移（避免 Binance -1021）
- 网络探测达标：success_rate≥0.98、p95≤1200ms、max_consecutive_failure_sec≤10s
- 密钥最小权限：Testnet/主网严格隔离；日志与报告不包含敏感字段
- secrets 提供方式（二选一）：\n  - 环境变量：BINANCE_API_KEY / BINANCE_API_SECRET\n  - 文件：设置 BINANCE_SECRETS_FILE 指向一个 JSON（格式参考 docs/binance_secrets.example.json）
- OUTPUT_DIR 有足够磁盘空间，且具备轮转/归档计划

## 1) 离线回归（必须）

- `python -m tools.local_acceptance --mode offline --profile smoke`
- 验收报告与产物链齐全：healthcheck/recon/risk/snapshot/soak_summary（如适用）

## 1.1) 生成服务器运行时最小发布包（推荐）

目标：服务器只保留“自动化做空盈利系统”运行必需内容（代码/配置/systemd），不携带 docs/tests 等开发材料。

- 生成发布包：
  - `python -m tools.quantctl release bundle --mode runtime_phasee --release-name runtime_phasee_<ts>`
- 包内默认包含：`src/`、`tools/`、`configs/`、`deploy/systemd/`、核心入口脚本与 requirements
- 包内默认排除：`docs/`、`tests/`、`scripts/`、`data/`、本地产物与 secrets

## 2) 在线 smoke（Testnet，必须）

- 设置环境：`EXECUTOR_MODE=LIVE`、`BINANCE_TESTNET=1`、配置好 secrets
- 运行：`python -m tools.production_gate --profile online_smoke`
- 关键判定：
  - `M10_HEALTHCHECK PASS` 且 `exchange_skew_ms` 为数值且 |skew|≤900ms
  - 若出现 `time_skew_warn`，必须解释并在进入实盘前消除根因

## 3) 长跑证据（放量前必做）

- 2h：`python -m tools.production_gate --profile soak_2h`
- 24h：`python -m tools.production_gate --profile soak_24h`
- 重点看：
  - soak_summary 的 time skew 分布（p95/max）与超阈次数
  - 是否出现 ONLY_REDUCE/HALT（以及原因是否可接受/可恢复）
  - 写盘增长与轮转是否符合预期

## 4) 实盘灰度（默认 ONLY_REDUCE 起步）

- 先以 ONLY_REDUCE 运行 24h，确认无人工干预即可稳定
- 再开放极小仓位开仓（白名单品种、保守阈值），每次放量都要求上一轮 gate 报告与 24h soak 证据达标

## 5) 回滚与应急

- 明确一键降级路径：ONLY_REDUCE / HALT
- 明确恢复条件：时间偏移恢复、网络稳定、API 可用性恢复
- 保留最近一次完整 OUTPUT_DIR 证据链（用于复盘与对比）
