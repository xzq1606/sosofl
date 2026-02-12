# M14 阈值定标交接指南（Phase E）

目标：把“能不能升档”的争论从口水战收敛成可审计门槛；接手团队只需读产物就能复现结论。

## 0) 结论口径（必须统一）

- M14 只回答一件事：在给定窗口内，当前实盘表现是否满足“继续放量”的最低可接受条件。
- M14 的输出只以 OUTPUT_DIR 的产物为准，不以回测或主观经验替代。
- 建议把 M14 定标结果固化到 `configs/m14_acceptance.json` 并入库。

## 1) 数据源（事实源文件）

位于 `OUTPUT_DIR`：

- 盈利（事实源）：`live_pnl_daily.csv`
- 归因（可选门槛）：`daily_attribution.json`
- 成本偏差（可选门槛）：`cost_deviation_report.json`
- 汇总日报：`daily_status.json`

## 2) 你需要产出的“定标结果”

最终只需要产出两类东西：

1) `configs/m14_acceptance.json` 的一组参数（建议先保守，再逐步收紧）
2) 一份定标证据（建议粘贴到会议纪要）：
   - 最近 N 天 `live_pnl_daily.csv` 的窗口摘要（sum_net_income、max_drawdown）
   - 归因覆盖率（如启用）与成本偏差（如启用）是否稳定
   - 为什么选这些阈值（一句话原则：宁可保守拦截，也不要放宽掩盖问题）

## 3) 推荐的定标流程（30–60 分钟）

### 3.1 先做“是否可用”的检查（不通过就不要定阈值）

- `live_pnl_daily.csv` 是否连续覆盖 ≥ `min_days_covered`
- `daily_status.json` 是否能生成且包含 attribution/cost_deviation（如果你打算启用这两项门槛）
- 若存在断档：先修数据链路，再谈阈值

### 3.2 再定“硬门槛”（建议交接前就确定）

在 `configs/m14_acceptance.json`：

- `window_days`：建议 7（更短容易过拟合，更长反馈慢）
- `min_days_covered`：建议 3–5（先保证数据覆盖）
- `min_sum_net_income`：建议先设为 0（不亏即可），后续再收紧
- `max_drawdown_abs`：建议先给一个很宽的上限，待成本与策略稳定后再收紧

建议用工具把“窗口事实 + 推荐参数”落成可复现证据：

```bash
export OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
cd /opt/quant-sosofl

python -m tools.m14_calibration_report --window-days 7 --min-days-covered 3
```

会生成：

- `OUTPUT_DIR/m14_calibration_report.json`
- `OUTPUT_DIR/m14_calibration_evidence.md`

若你要把推荐配置直接落成一个候选文件（再走 PR 入库）：

```bash
python -m tools.m14_calibration_report --window-days 7 --min-days-covered 3 --out-cfg /tmp/m14_acceptance_candidate.json
```

### 3.3 最后定“解释性门槛”（建议先观测 1 周再启用）

- `min_attribution_abs_income_symbol_ratio`：归因覆盖率（例：0.85）\n
  启用条件：daily_attribution 的口径已稳定、不会频繁空缺
- `max_fee_bps_deviation` / `max_slippage_bps_mean_deviation`：成本偏差（例：2–3 bps）\n
  启用条件：cost_deviation_report 的预期成本模型已稳定

## 4) 默认建议（交接前可直接采用的保守起点）

建议先把 `configs/m14_acceptance.json` 保持为“保守但不误杀”的设置：

- `window_days=7`
- `min_days_covered=3`
- `min_sum_net_income=0.0`
- `max_drawdown_abs` 暂不收紧（保持很大）
- attribution/cost deviation 相关阈值先保持 null（先观测，不立刻拦截）

然后在接手团队稳定运行 1–2 周后，再把 attribution/cost deviation 逐步启用为硬门槛。

## 5) 验收标准（交接签字可用）

- 接手团队能解释：当前 M14 PASS/FAIL 的原因，且能指向具体产物字段（来自上述四个文件）
- 调整阈值后，能在 test OUTPUT_DIR 上复现 PASS/FAIL 变化（不依赖交易所网络）
