# `results/` 目录结构与成果导航

> **最快查看方式**：直接双击 **[index.html](index.html)**（或根目录的 [启动总控展示.bat](../启动总控展示.bat)），在一个网页内总览全项目架构、流水线审计日志、全部仿真视频/动图与定量曲线！

| 路径 | 归属阶段 | 内容说明 |
|---|---|---|
| **[index.html](index.html)** | 总控门户 | **一站式全项目展示门户**（由 `run_pipeline.py` 自动生成，双击浏览器打开） |
| `unified_showcase/pipeline_manifest.json` | 总控流水线 | 5 阶段端到端闭环实测清单（规则/账本/Reflexion/RAX/Piper/全部基准） |
| `sim/` | 双臂 & CFMs 仿真 | 3 段高清对比视频（`mujoco_3way_comparison.mp4`、`mujoco_cross_dual_demo.mp4`、`mujoco_multi_scenario_demo.mp4`）、4 张海报、三联曲线、CFMs U 形避障图与报告 |
| `sim_LaoTang_desk2_20261224_114105/` | 单臂 3D A\* 多步仿真 | 队友 `run_sim.py` 多步连续任务实测归档（`report.html`、`demo.gif`、`trajectory.json`） |
| `demo_task.*` / `blocked.*` / `vlm_*` / `offline_*` | VLM 与规则回归 | 离线 15 样例、在线 `qwen2.5vl:7b` 10 样例实测报告与典型 HTML 可视化 |
| `reference_demos/` | 周报参考归档 | 实验室前期 Piper/cuRobo 与 Isaac Lab 五阶段 PPO 探索演示视频 |
