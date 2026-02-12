# Phase E 控制面互斥（全局锁覆盖清单与执行规则）

目标：避免 timer/手工触发/自动化动作在同一 `OUTPUT_DIR` 上并发写入，造成口径割裂、产物破坏或不可复现的问题。

## 1) 两层互斥

- 进程单实例（单入口只跑一个）：executor_loop / fast_gate / supervisor
- 控制面互斥（会改“控制面状态/发布/升档/回滚/止血”的动作）：control_plane lock（可选强制）

## 2) 互斥覆盖清单

| 类别 | 入口 | 触达的关键写入 | 互斥方式 |
|---|---|---|---|
| Executor | `run_executor_loop.py` | `healthcheck.json`、`executor_events.jsonl`、`risk_events.jsonl`、`live_pnl_*` | Linux `executor_loop.lock` / Windows `Global\\QuantSoSoFl-ExecutorLoop` |
| Gate Runner | `python -m tools.fast_gate` | `acceptance_runs/*`、gate 报告 | Linux `fast_gate.lock` / Windows `Global\\QuantSoSoFl-FastGate` |
| Supervisor | `python -m tools.supervisor` | 调度 fast_gate/m6_watch/maintenance 等 | Linux `supervisor.lock` / Windows `Global\\QuantSoSoFl-Supervisor` |
| Control Plane | `python -m tools.phase_e_pipeline_controller --apply` | `ops_state.json`、`pipeline_report.json`、`decision_bundle.json` 等 | `phasee_control_plane.lock`（仅在 `PHASEE_CONTROL_PLANE_ENFORCE=1` 时强制） |
| Control Plane | `python -m tools.phase_e_plan_publish --publish` | `execution_plan_latest.txt`、`execution_plan_YYYYMMDD.csv`、`plan_publish_report.json` | `phasee_control_plane.lock`（仅在 `PHASEE_CONTROL_PLANE_ENFORCE=1` 时强制） |
| Control Plane | `python -m tools.ops_pause on/off` | `ops_state.json` | `phasee_control_plane.lock`（仅在 `PHASEE_CONTROL_PLANE_ENFORCE=1` 时强制） |
| Control Plane | `python -m tools.phase_e_auto_upgrade` | 写 env/档位覆盖与升级状态 `*_state.json` | `phasee_control_plane.lock`（仅在 `PHASEE_CONTROL_PLANE_ENFORCE=1` 时强制） |
| Control Plane | `python -m tools.phase_e_auto_rollback` | 写 env/档位覆盖与回滚状态 `*_state.json` | `phasee_control_plane.lock`（仅在 `PHASEE_CONTROL_PLANE_ENFORCE=1` 时强制） |
| Control Plane | `python -m tools.phase_e_apply_env_profile` | 写 env profile 覆盖 | `phasee_control_plane.lock`（仅在 `PHASEE_CONTROL_PLANE_ENFORCE=1` 时强制） |

## 3) 执行规则（强制控制面时）

当启用 `PHASEE_CONTROL_PLANE_ENFORCE=1`：

1. 所有“会改变控制面状态”的命令都必须通过双钥匙解锁：
   - `PHASEE_CONTROL_PLANE_UNLOCK=1`
   - `PHASEE_CONTROL_PLANE_TOKEN` 与 `PHASEE_CONTROL_PLANE_TOKEN_CONFIRM` 完全相同
2. 同一时刻只允许一个控制面动作持有 `phasee_control_plane.lock`；拿不到锁则直接 FAIL，避免并发写盘。
3. 只在需要执行“发布/升档/回滚/止血”等动作时开启解锁；日常只读（看产物/看报告）不需要解锁。

## 4) 只读动作（不需要控制面解锁）

- 读 `decision_bundle.json` / `decision_summary.md` / `status_snapshot.json`
- 跑只读 gate（不带 apply 的检查）与报表生成（不会写控制面状态的那些）
