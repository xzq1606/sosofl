# 开发环境配置文档（quant-sosofl）

## 元信息

- 文档编号：HANDOVER-02
- 文档名称：开发环境配置
- 版本号：v1.0
- 最后更新：2026-01-19
- 适用范围：开发/测试
- 仓库版本：git=821efde6c3a90d07116bde852546537b41e77aef
- 维护人/交接人：TBD

## 1. 开发环境搭建指南（Windows / Linux 通用）

### 1.1 获取代码

```bash
git clone <repo_url>
cd quant-sosofl
```

### 1.2 Python 虚拟环境与依赖安装

```bash
python -m venv .venv
```

Windows（PowerShell）：

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Linux：

```bash
source ./.venv/bin/activate
pip install -r requirements.txt
```

### 1.3 运行最小自检

```bash
python -m tools.qa_check
```

## 2. 依赖库清单与版本要求

- 依赖清单：见 [requirements.txt](file:///e:/quant-sosofl/requirements.txt)
- Python 版本：未在仓库固定（建议使用现代 3.x；以 `python -m tools.qa_check` 可通过为准）

## 3. 配置文件模板与说明

### 3.1 环境变量模板

- 通用模板（开发参考）：[deploy/env.example](file:///e:/quant-sosofl/deploy/env.example)
- systemd 生产模板： [deploy/systemd/env.example](file:///e:/quant-sosofl/deploy/systemd/env.example) → `/etc/quant-sosofl/env`
- Secrets 示例（仅示例，不得提交真实值）：[secrets/binance.example.json](file:///e:/quant-sosofl/secrets/binance.example.json)

### 3.2 关键契约（必须理解）

- `OUTPUT_DIR`：产物根目录（生产固定：`/var/lib/quant-sosofl`；仓库根 `reports/` 软链到该目录）
- `OUTPUT_DIR_STRICT=1`：严格模式（生产建议开启）
- `LOCK_DIR`：锁目录（单机建议与 `OUTPUT_DIR` 相同）

### 3.3 Gate / Profile 配置

- `configs/profiles/*.json`：smoke/prod/rollout 等组合开关
- `configs/m*_acceptance.json`：各里程碑阈值（M5/M6/M9–M14 等）
- `configs/risk_policy*.json`：风控策略

## 4. 本地调试与测试流程

### 4.1 本地生成执行计划（示例：testnet）

```powershell
$env:PYTHONPATH='E:\quant-sosofl'
$env:PIPELINE_CONFIG='configs/daily_pipeline_testnet_live.json'
$env:SKIP_EXECUTOR_ON_PIPELINE='1'
python run_daily_pipeline.py
```

### 4.2 本地执行器循环（示例：testnet）

```powershell
$env:PYTHONPATH='E:\quant-sosofl'
$env:PIPELINE_CONFIG='configs/daily_pipeline_testnet_live.json'
python run_executor_loop.py
```

### 4.3 常用工具入口

- 快速自检：`python tools/fast_gate.py`（或 `--quick`）
- 聚合准入：`python tools/production_gate.py --profile smoke`
- 日报产出：`python tools/daily_status.py`
- 交接自检：`python -m tools.handover_check --pretty`

## 变更记录

| 日期 | 版本 | 变更人 | 说明 |
|---|---:|---|---|
| 2026-01-19 | v1.0 | SOSOFL | 初始化交接版 |

