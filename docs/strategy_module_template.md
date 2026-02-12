# 策略模块（研究→产线）模板

目标：让新增策略以“产物驱动”的方式接入系统，做到可复现、可门禁、可回滚。

## 产物契约（OUTPUT_DIR）

每个策略模块建议产出三类文件（同一套命名规则，便于 Phase E 消费与审计）：

### 1) candidates（候选/信号）

- JSON：`<module>_candidates.json`
- CSV：`<module>_candidates.csv`

JSON 建议字段：

```json
{
  "ts_ms": 0,
  "schema": "<module>_candidates_v1",
  "output_dir": "…",
  "inputs": {},
  "results": [
    {
      "symbol": "BTC/USDT",
      "score": 0.0,
      "eligible": true,
      "no_go_reason": "",
      "meta": {}
    }
  ]
}
```

CSV 建议列：

- `symbol,score,eligible,no_go_reason`（可再扩展成本/资金费/风险解释等列）

### 2) stability matrix（稳健性矩阵）

- JSON：`<module>_stability_matrix.json`
- CSV：`<module>_stability_matrix.csv`

建议按维度汇总（示例）：`interval × cost_bps_roundtrip × universe`，并提供 aggregate 指标（均值收益、PnL/DD、样本数等）。可参考 Pump-Fade 的矩阵产物。

### 3) gate report（门禁）

- JSON：`<module>_gate_report.json`

建议字段：

```json
{
  "ts_ms": 0,
  "schema": "<module>_gate_v1",
  "ok": true,
  "reasons": [],
  "decision_weight_mult": 1.0,
  "refs": {
    "candidates": "<module>_candidates.json",
    "stability_matrix": "<module>_stability_matrix.json"
  },
  "inputs": {}
}
```

`decision_weight_mult` 用于把门禁结论落到执行规模（在 execution_plan 生成阶段统一应用），`ok=false` 建议配合 Phase E 的统一止血链路（pause_entries/告警/回滚）。

## 接入路径（推荐顺序）

1) 先实现 candidates（只研究，不下单）
- 产出 candidates JSON/CSV
- 在 daily_status 中展示“启用/关闭、Top 候选、原因”

2) 再实现 stability matrix（跨窗口/成本/标的集的稳健性）
- 产出矩阵 JSON/CSV
- 将矩阵纳入 artifact contracts（缺失/过期即 NO-GO）

3) 最后实现 gate（可机判）
- 产出 gate_report.json
- Phase E policy 开关控制启用
- 将 gate_report 纳入升档准则（例如 M16 升档检查）

4) 接入 execution_plan（规模落地）
- execution_plan 生成阶段读取 gate_report.json 并应用 `decision_weight_mult`
- 将 `DecisionWeightMult/AppliedWeightMult` 固化到 execution_plan 列，形成证据链

## 可参考实现

- Pump-Fade 候选与矩阵：`run_daily_pipeline.py` + `tools/pump_fade_signal_report.py` + `tools/pump_fade_stability_matrix_report.py`
- Pump-Fade 门禁：`tools/pump_fade_gate.py`
- 产物契约：`configs/phase_e_artifact_contracts.json`
- 升档机判：`tools/m16_phase_e_upgrade_gate.py`

