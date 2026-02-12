# 运行契约（OUTPUT_DIR / profiles / 产物规范）

## 1. OUTPUT_DIR（唯一真根）

- 所有读写产物必须以 `OUTPUT_DIR` 为根目录
- 允许默认值（无 `OUTPUT_DIR` 时使用 `reports`），但禁止“在 `OUTPUT_DIR` 之外再隐式回退扫目录”来找关键输入

## 2. profiles（放量档位与运行态一致性）

- profile 文件：`configs/profiles/<name>.json`
- profile 可以提供：
  - `env`：用于覆盖运行环境（例如 `RISK_POLICY_PATH`、`BINANCE_TESTNET`、`OUTPUT_DIR` 等）
  - `m6_cfg/m7_cfg/...`：门禁配置路径
- 要求：同一条链路内（supervisor → fast_gate → production_gate → executor_loop）必须使用一致的 profile/env overlay

## 3. risk_policy（风控策略版本化）

- 默认路径：`configs/risk_policy.json`
- 可通过 `RISK_POLICY_PATH` 覆盖（用于灰度档位/分档限额）
- 要求：任何 gate run 必须记录实际使用的 risk_policy 路径与 sha256

## 4. 关键产物（最小字段契约）

以下仅定义“运行依赖的最小字段”，其它字段可扩展但必须向后兼容。

### 4.1 healthcheck.json

- 必须包含：`ts_ms`、`output_dir`、`mode`、`pause_entries`

### 4.2 risk_events.jsonl（每行）

- 必须包含：`ts_ms`、`output_dir`、`new_mode`、`reason`

### 4.3 reconciliation_report.jsonl（每行）

- 必须包含：`ts_ms`、`output_dir`、`severity`、`counts`、`diffs`

### 4.4 acceptance_runs/<run_id>/acceptance_run.json

- 必须包含：`run_id`、`ts_ms_start`、`status`、`env`、`risk_policy`

## 5. 禁止项（避免补丁式开发的硬约束）

- 禁止在关键输入选择上隐式回退扫描固定目录（例如固定 `reports/`）
- 禁止在子进程调用链中出现“部分步骤吃到 profile env，部分步骤不吃到”的不一致
- 禁止锁/关键状态读取失败时默认放行（必须 fail-closed，并输出告警）

