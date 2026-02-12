# 主网放量阶梯（配置集）

目标：把“是否放量”从拍脑袋变成可复现的配置与门禁裁决。

## 1. 组成

- Pipeline（每日生成执行计划）：`configs/daily_pipeline_mainnet_rollout_*.json`
- 组合预算（计划内预算裁剪）：`configs/strategy_allocations/mainnet_rollout_*.json`
- 生产门禁（Go/No-Go）：`configs/profiles/rollout_*.json`（供 `python tools/production_gate.py --profile ...`）
- 风控策略：`configs/risk_policies/risk_policy_rollout_*.json`（由 profile 的 env 注入）

## 2. 阶梯档位（建议顺序）

| 档位 | 目标 | Pipeline Config | Strategy Allocation | Gate Profile |
|---|---|---|---|---|
| 0 | Dry-run 稳态（不追求成交） | `configs/daily_pipeline_mainnet_rollout_0_dryrun.json` | `configs/strategy_allocations/mainnet_rollout_0_dryrun.json` | `rollout_dryrun` |
| 0.5 | 100 USDT 试水（单标的，强风控） | `configs/daily_pipeline_mainnet_rollout_100.json` | `configs/strategy_allocations/mainnet_rollout_100.json` | `rollout_100` |
| 0.7 | 300 USDT 桥接（成本曲线斜率） | `configs/daily_pipeline_mainnet_rollout_300.json` | `configs/strategy_allocations/mainnet_rollout_300.json` | `rollout_300` |
| 0.9 | 800 USDT 桥接（1k 前缓冲） | `configs/daily_pipeline_mainnet_rollout_800.json` | `configs/strategy_allocations/mainnet_rollout_800.json` | `rollout_800` |
| 1 | 小额实盘（单标的） | `configs/daily_pipeline_mainnet_rollout_1k.json` | `configs/strategy_allocations/mainnet_rollout_1k.json` | `rollout_1k` |
| 2 | 受控放量（2 标的） | `configs/daily_pipeline_mainnet_rollout_5k.json` | `configs/strategy_allocations/mainnet_rollout_5k.json` | `rollout_5k` |
| 3 | 放量（含盈利门） | `configs/daily_pipeline_mainnet_rollout_15k.json` | `configs/strategy_allocations/mainnet_rollout_15k.json` | `rollout_15k` |
| 4 | 规模化（含盈利门 + 更长验收） | `configs/daily_pipeline_mainnet_rollout_25k.json` | `configs/strategy_allocations/mainnet_rollout_25k.json` | `rollout_25k` |

## 3. 切换原则（强制）

- 每次只改一个维度：标的数 / 预算 / 杠杆 三选一
- 任何异常先止血：`python tools/ops_pause.py on`，恢复后再评估放量
- 放量前先过门禁：`python tools/production_gate.py --profile <档位>`

## 4. 盈利门（M14）

- 档位 3/4 默认开启 `require_m14`，并使用：
  - `configs/m14_acceptance_rollout_15k.json`
  - `configs/m14_acceptance_rollout_25k.json`

盈利门强调：净收益要显著高于“成本误差带”，且归因覆盖率/费用偏差/滑点偏差满足阈值。

## 5. 100 USDT 试水（推荐做法）

- 先跑 0 档确认产物链：`rollout_dryrun`
- 再切到试水档位（0.5）：`rollout_100`
- 原则：先确认“能正确成交 + 有止损 + 对账 OK + cost_deviation 可解释”，不要急着看盈利
