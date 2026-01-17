# 盈利迭代 Playbook（工程主线并行，不偏离准入口径）

## 原则

- 盈利改动必须可回归：每次改动都要能复现结果与证据链（reports/logs）。
- 不牺牲稳定性换收益：任何“收益提升”都必须通过同一套 gate（至少 smoke + 2h）。
- 标准不口头约定：强度由 cfg 决定（smoke/2h/3h/24h），并在验收产物里记录 cfg_path。

## 迭代类型 → 必跑 Gate

### 1) 数据/口径改动（费用/资金费/滑点/对账口径）

- 必跑：`python tools/fast_gate.py --quick`
- 必跑：`python tools/production_gate.py --m6-cfg configs/m6_acceptance_smoke.json`
- 建议（每天候选）：`scripts/start_m6_soak_autoverify.ps1 -Mode 2h`

### 2) 策略逻辑改动（信号/过滤/止损/持仓规则）

- 必跑：`python tools/fast_gate.py`
- 必跑：`python tools/production_gate.py --m6-cfg configs/m6_acceptance_smoke.json`
- 建议（候选/合并前）：`scripts/start_m6_soak_autoverify.ps1 -Mode 2h`

### 3) 执行/风控改动（下单、撤单、对账、降级策略）

- 必跑：`python tools/production_gate.py --m6-cfg configs/m6_acceptance_smoke.json`
- 必跑（候选/合并前）：`scripts/start_m6_soak_autoverify.ps1 -Mode 2h`
- 上线/放量前：`scripts/start_m6_soak_autoverify.ps1 -Mode 3h`（或 `-Mode 24h`）

## 交付证据（每次实验必须提供）

- `reports/runs/<run_id>/manifest.json`（定位 output_dir）
- `reports/m6_auto_verify.json`（PASS/FAIL + 输出摘要）
- `logs/m6_soak_<mode>_<timestamp>.log`（完整原始日志）

