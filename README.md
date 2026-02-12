# quant-sosofl

最后更新：2026-01-19  
仓库版本：git=821efde6c3a90d07116bde852546537b41e77aef

## 这是什么

把量化交易系统从“能跑”收敛到“可验收、可观测、可追溯、可投产”：

- 统一以 `OUTPUT_DIR` 产物为事实依据（health/risk/recon/events/pnl/日报/归因/成本偏差）
- 以 gates/milestones 固化质量门槛（分钟级快跑 + 小时级/24h 长跑）
- 以 systemd/脚本纳管运行并支持一键部署回滚

## 快速开始（开发）

```bash
python -m venv .venv
```

Windows（PowerShell）：

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m tools.qa_check
```

## 主要入口

- 单次执行：`python run_executor.py`
- 循环执行：`python run_executor_loop.py`
- 分钟级自检：`python -m tools.fast_gate --quick`
- 聚合准入：`python -m tools.production_gate --profile smoke`
- 日报：`python -m tools.daily_status`

## 文档

- 文档目录说明： [docs/README.md](file:///e:/quant-sosofl/docs/README.md)
- 交接文档索引： [handover/README.md](file:///e:/quant-sosofl/docs/handover/README.md)
- 运维手册： [ops_runbook.md](file:///e:/quant-sosofl/docs/ops_runbook.md)

