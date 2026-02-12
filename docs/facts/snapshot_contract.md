# Facts 快照契约（建议统一格式）

目标：让接手团队能在 10 分钟内回答“服务器在跑什么/产物在哪/是否健康/如何复现”。

## 最小字段（必须包含）

- 采集时间（含时区）
- 采集机器信息（hostname、OS、Python 版本）
- 仓库版本指纹（git hash 或等价信息）
- OUTPUT_DIR/LOCK_DIR 的最终值
- systemd/任务计划的运行态（服务/定时器/最后触发时间）
- 关键产物新鲜度（healthcheck.json、decision_bundle.json、acceptance_runs 最新 run）

## 推荐把快照分成两层

- Facts（事实）：命令输出/脚本输出/文件存在性与时间戳
- Notes（解释）：差异解释与风险提示（例如“服务 inactive 但进程仍在跑”这种真实情况）

## 最重要的原则

- Facts 层要能被他人复现与验证
- Notes 层要把“这是设计如此”与“这是风险/偏差”说清楚
