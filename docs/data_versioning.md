# 数据与产物版本化（量化项目约定）

## 目标

- 代码与配置可审计、可回滚（Git）
- 大数据/模型/回测输入可复现且不拖垮仓库体积（DVC + 对象存储）
- 生产运行证据链可追溯但不污染代码评审（OUTPUT_DIR）

## 三条路径，各司其职

### 1) Git（确定性输入与规则）

放入 Git：

- `src/`、`tools/`、`run_*.py`
- `configs/`（策略参数、门禁政策、profiles）
- `deploy/`、`deployment/`、`scripts/`（交付与运维入口）
- `docs/`（runbook、证据链口径、契约）

不放入 Git：

- 日志、reports、执行产物、打包文件、临时 staging

### 2) OUTPUT_DIR（生产运行证据链）

放入 OUTPUT_DIR：

- `decision_bundle.json`
- `acceptance_runs/<run_id>/production_gate_report.json`
- `execute_plan_result.json`、`executor_events.jsonl`、`healthcheck.json`
- 各类 `*_report.json`、`*.jsonl`（以 run_id 或 ts 归档）

原则：

- OUTPUT_DIR 产物不进入 Git；需要留档时打包上传对象存储，并保留 manifest/hash。

### 3) DVC（大数据/模型/回测输入）

建议用 DVC 管理：

- `data/`：行情、特征、回测输入、缓存后的中间数据
- `artifacts/`：模型权重、研究阶段产物、批量回测输出（不包含生产证据链）

约定：

- Git 只提交 `.dvc` 元文件、`dvc.yaml`、`dvc.lock` 等元数据
- 真实数据落对象存储（S3/OSS/MinIO 等），凭证放在本机/服务器的 DVC local config，不进 Git

## Git LFS（仅用于少量必须随仓库权限走的二进制）

仅当满足以下条件才用 LFS：

- 体量不大、更新频率不高
- 必须跟仓库权限一起管理（例如少量图像/小型二进制）

否则优先 DVC。

