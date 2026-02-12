# 接手编程：四条学习路径

目标：让新团队不依赖口述，按路径完成“能跑、能读结论、能定位代码、能改小功能并验证”的最小上手闭环。

建议顺序：

1) [A. 计划生成（Pipeline）最小闭环](path_a_pipeline_min_loop.md)
2) [B. 执行闭环（Executor）与事件流](path_b_executor_events.md)
3) [C. 门禁与 Phase E 裁判（证据链）](path_c_gates_phase_e.md)
4) [D. 策略开发与安全改动（从改代码到验收）](path_d_strategy_dev.md)

完成四条路径后，你应该可以：

- 解释 `OUTPUT_DIR` 是唯一真相目录，知道要看哪些产物文件
- 读懂 `decision_bundle.json` 的 decision/action/reasons/refs
- 从一个产物倒推出入口脚本、核心模块、以及对应的测试用例
