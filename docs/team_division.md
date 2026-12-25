# Desk-Safety 项目全链路流程与 3 人团队分工明细（终版）

> **文档定位**：面向《专业工程训练》课程 3 人开发与答辩小组，系统阐述**6 阶段有机闭环项目流程、模块间数据血缘契约、3 人精准分工矩阵、接口验收标准与答辩陈述排期**。
> **当前项目交付状态**：17 条统一安全规则（v1.3）、79/79 全量自动化测试（Windows 69 + WSL MuJoCo 10）、15/15 离线回归、VLM 100% 协议通过率、同布局单双臂融合仿真、Mini-Safe-RAX 3 轮探索封存闭环、CFMs 100/100 U 形避障、**Franka Emika Panda 7-DOF + 双 RGB-D 点云 PCA 感知 + ROS 2 Jazzy / RViz2 三节点工程包**与 Piper 真机桥接。

---

## 一、项目全链路有机闭环流程（6 阶段单一数据源架构）

本系统以 `safety/mission_orchestrator.py`（由 `run_pipeline.py` 一键驱动）作为总控中枢，以**单一 3D 布局源**（`data/sim_layouts/lidded_cup_clarify.json`）或真实桌面图像为入口，每一阶段的输出直接作为下一阶段的输入，形成可追溯、可审计的 6 阶段有机闭环：

```text
[1. 感知 / 3D 布局源 (SSOT)]
    │  桌面实拍图 (Ollama qwen2.5vl:7b)  或  3D 布局编辑器 (sim_editor.py -> layout.json)
    ▼  输出：统一语义 scene + 精确 3D 坐标 positions_3d + 目标位置 goal_xyz
[2. 17 条安全规则引擎与失效安全澄清 (safety/core.py)]
    │  单/多步原子预检 (analyze / analyze_sequence)
    │  • 未知液体/未知锐利状态 -> needs_clarification（强制暂停询问操作员）
    │  • 确认后 -> ready_for_review + SHA-256 输入快照冻结 (input_snapshot)
    │  • 高危禁令（水杯放电脑上方 / 易碎上堆叠等）-> blocked + Reflexion 安全替代建议
    ▼  输出：confirmed_analysis (constraints + snapshot_id)
[3. CRoSS 证据账本与遮挡保守维护 (safety/ledger.py)]
    │  接收同一份 confirmed_scene，执行三值风险状态机（有风险 / 无风险 / 未知）
    │  • 正常观测 -> 原子版本提交 (v1)
    │  • 相机遮挡/跟踪丢失 -> 拒绝解除保护 (admitted=False, pending_confirmation)
    │  • 同一身份复测确认 -> 授权恢复并提交新版本 (v2)
    ▼  输出：已授权版本 commit_version 与有效保护区状态
[4. 3D WorldACI + Mini-Safe-RAX 技能封存门控 (safety/world_aci.py + sim/mini_safe_rax.py + safety/skill_library.py)]
    │  • Mini-Safe-RAX 在 MuJoCo 中自动完成 3 轮「探索试错 → Reflexion 调参 → Harness 封存」：
    │      Round 1 无规则高速 (100% 违规, 20.0°) -> rejected_unsafe
    │      Round 2 单臂 CBF 绕行 (0% 违规, 19.45 s) -> rehearsal
    │      Round 3 双臂 CRoSS-Dual (95% 完成, 0% 违规, 5.6°, 10.69 s) -> sealed
    │  • SkillLibrary 加载实测封存参数 (v=0.095 m/s, pad=0.010 m)，与 WorldACI 联动门控
    ▼  输出：双臂移障计划 dual_plan + 封存技能速度/净空参数 + 安全准入结果
[5. 多范式物理仿真验证 (run_unified_sim.py + run_sim.py + sim/mujoco_cross_sim.py + sim/cfm_u_trap_sim.py)]
    │  • 同布局有机融合对比：同一份 lidded_cup_clarify.json 上同场运行
    │      单臂 6-DOF 3D A*（0 违规, 10.64 s） vs 双臂 CRoSS-Dual（0 违规, 9.34 s, 0.000 mm 误差, 提速 12.2%）
    │  • 4 场景 20 局蒙特卡洛（双臂 20/20 零违规，较单臂提速 51.6%）
    │  • CFMs (ICF+CCF) 100 起点 U 形障碍压测（100/100 安全续行与到达，验证消除 CBF 局部极小死锁）
    ▼  输出：高清 WebM/MP4 视频、三联物理曲线、定量统计 JSON 与总控门户 results/index.html
[6. Piper 双臂真机安全包络编译与硬件互锁 (safety/piper_bridge.py)]
    │  直接消费：上游布局 goal_xyz + Stage 2 规则安全包络 + Stage 4 Mini-Safe-RAX 封存限速
    │  • 4×4 手眼外参变换至基座坐标系 + 生效限速 min(规则限速, RAX 封存限速)
    │  • 标定校验 + 硬件急停互锁 + 高危指令 100% 拦截 (dispatched=False)
    ▼  输出：可下发真机的基座系控制包与安全审计日志
```

---

## 二、3 人团队精细分工明细

| 成员 | 核心定位 | 负责的工程阶段 | 归属核心代码与资产 | 上下游接口契约 | 核心定量交付成果 |
|---|---|---|---|---|---|
| **成员 A（`lizhenghai`）** | **统一 3D 场景标准、单臂 6-DOF 规划与 VLM 实拍评测负责人** | 阶段 1（3D 布局源 + 实拍图 VLM 评测）+ 阶段 2（堆叠/锐利规则扩展）+ 阶段 5（单臂 3D A\* 多步仿真） | `sim_editor.py`、`run_sim.py`、`sim/scene_builder.py`、`sim/planner_3d.py`、`sim/ik_controller.py`、`sim/camera.py`、`data/sim_layouts/*.json`、`data/photos/*`、`evaluate_vlm.py`、`tests/test_sim.py` | **向上**：提供 `sim_editor.py` 可视化编辑与 `.stl/.obj` 导入，定义全组统一 `layout.json` 场景契约<br>**向下**：通过统一布局直接喂给成员 B（Franka Panda/ROS 2）与成员 C（双臂 CBF），同步交付 VLM 基线 `0%→100%` 实拍评测 | 3D 交互布局编辑器（三引擎统一兼容）、10/10 MuJoCo 仿真单测、LaoTang_desk2 多步抓放（小刀手柄抓握 + 手办稳态堆叠）GIF/报告、同布局单臂 3D A\*（`0` 违规 / `10.64 s`）、VLM 实拍 100% 协议通过率 |
| **成员 B（`JuF-H`）** | **Franka Panda 7-DOF、双 RGB-D 点云 PCA 感知与 ROS 2 / RViz2 负责人** | 阶段 1（双 RGB-D 无真值点云感知 + 云端 VLM 兼容）+ 阶段 3（ROS 2 接入 CRoSS 遮挡悬停）+ 阶段 5（Franka Panda 7-DOF 仿真） | `sim/panda_scene.py`、`sim/rgbd_perception.py`、`run_panda_sim.py`、`panda_web.py`、`ros2_panel.py`、`ros2_ws/src/desk_safety_ros/*`、`sim/assets/franka_emika_panda/*`、`safety/provider.py`（VLM 格式兼容） | **向上**：消费成员 A 的统一布局与成员 C 的 17 条规则 / `EvidenceLedger` 遮挡账本<br>**向下**：严格传感器隔离（零真值读取），通过 ROS 2 话题/服务与 RViz2、双 Web 面板（自动兼容 Jazzy/Humble）交互 | Franka Panda 7-DOF DLS-IK 仿真、双视角融合点云（122,372 点，带盖水杯误差 **`1.9 mm`**）+ PCA 偏航角感知、ROS 2 三节点包（含 `/desk_safety/toggle_occlusion` 橙色遮挡悬停演示）、双 Web 控制台（`:8766` / `:8777`） |
| **成员 C（`coldusk` / `Tangzao-hustmser`）** | **17 条规则与 CRoSS 账本、双臂 CRoSS-Dual、Mini-Safe-RAX、CFMs 与总控集成负责人** | 阶段 2–3（17 条规则与 CRoSS 账本）+ 阶段 4（WorldACI + Mini-Safe-RAX）+ 阶段 5（双臂 & CFMs & 三范式总对照）+ 阶段 6（Piper 桥接与总控门户） | `data/rules.json`、`safety/core.py`、`safety/ledger.py`、`safety/world_aci.py`、`safety/skill_library.py`、`safety/piper_bridge.py`、`safety/mission_orchestrator.py`、`sim/mujoco_cross_sim.py`、`sim/mini_safe_rax.py`、`sim/cfm_u_trap_sim.py`、`run_pipeline.py`、`run_unified_sim.py`、`docs/*` | **横向总控**：制定 `rules.json` 与 `mission_orchestrator.py` 统一数据契约，将三方成果在同一 `lidded_cup_clarify` 场景下量化对照并编译为 Piper 真机安全包络 | 17 条统一规则（v1.3）、69/69 Windows 单测、15/15 离线回归、双臂 20/20 零违规提速 51.6%（`0.000 mm` 误差）、Mini-Safe-RAX 2.5 s 三轮封存（95%/0 违规）、CFMs 100/100 零卡死、`results/index.html` 三范式总控门户、课程 Word 报告与 12 页 PPT |

---

## 三、一键入口与协作验收清单

根目录仅保留 4 个编号清晰的一键入口，答辩现场与日常开发零混乱：

| 启动入口 | 对应环节 | 验收标准 |
|---|---|---|
| `1_启动总控展示.bat`（执行 `run_pipeline.py`） | 全链路 6 阶段有机闭环 + 门户生成 | 耗时 `< 50 ms`，生成 `results/index.html` 与 `pipeline_manifest.json`，6 步数据血缘全部亮绿，所有视频/图表正常播放 |
| `2_启动图像安全助手.bat`（执行 `app.py`） | 实拍图 VLM 感知 + 17 条规则人工澄清 | 支持单图/批量模式，未知液体/锐利物品触发保守澄清，确认后 `< 5 ms` 重算 |
| `3_启动3D布局编辑器.bat`（执行 `sim_editor.py`） | 3D 场景搭建与自定义 `.stl/.obj` 导入 | 可拖拽编辑并导出标准 `data/sim_layouts/*.json` 供单/双臂仿真复用 |
| `4_运行自定义布局仿真.bat`（执行 `run_sim.py`） | 单臂 6-DOF 3D A\* 多步仿真 | 支持带盖水杯二次澄清与多步任务执行，生成演示动图与 HTML 报告 |

> **合并前必跑回归命令**：
> 1. Windows：`py -3.11 run_pipeline.py` + `py -3.11 -m unittest discover -s tests`（69 passed）+ `py -3.11 evaluate.py`（15/15）
> 2. WSL MuJoCo：`MUJOCO_GL=egl /home/tzt/miniconda3/bin/python -m unittest discover -s tests -p "test_sim.py"`（10 passed）

---

## 四、答辩陈述分工与控时建议（总计 8～10 分钟）

| 环节 | 建议时长 | 主讲人 | 展示载体 | 核心讲清的逻辑主线 |
|---|---:|---|---|---|
| **1. 痛点与 6 阶段有机闭环架构** | 2.0 分钟 | 成员 C | PPT P1～P4 + `results/index.html` 顶部 6 步血缘条 | 说明为何不能用黑箱 VLM 直接控臂；展示一条指令如何从单一 3D 布局源贯穿 17 条规则、SHA-256 冻结、CRoSS 账本直至真机包络 |
| **2. 3D 布局编辑器与单臂 6-DOF 多步仿真** | 2.5 分钟 | 成员 A | `sim_editor.py` + `LaoTang_desk2` 动图 + 同布局单双臂对比表 | 展示 3D 交互式布景、带盖水杯二次澄清、小刀手柄抓握与易碎品堆叠避让，引出单臂绕行耗时长的问题 |
| **3. Franka Panda 双 RGB-D 点云与 ROS 2 / RViz2** | 2.5 分钟 | 成员 B | `panda_web.py` / `ros2_panel.py` + RViz2 截图 | 讲清严格传感器隔离（不读真值）、双 RGB-D 融合点云 + PCA 朝向估计与 ROS 2 Jazzy 三节点架构如何平滑对接真机 |
---

## 五、8 周（2 个月）工程演进时间线（答辩工作量自证）

| 周期 | 核心里程碑 | 攻克的真实工程难点与量化前后对比 |
|---|---|---|
| **第 1～2 周** | 痛点调研 + VLM 基线评测 + 13 条规则雏形 | 暴露纯 VLM 协议通过率 `0%`、大图超时问题 → 引入预处理与输出规范化，协议通过率跃升至 **`100%`**，速度提升 `3×` |
| **第 3～4 周** | 3D 交互布局编辑器 + 单臂 6-DOF 3D A\* + 17 条规则 | 新增堆叠与锐利规则、带盖水杯二次澄清、多步原子预检，完成 `LaoTang_desk2` 多步抓放与 10 项 MuJoCo 单测 |
| **第 5～6 周** | CRoSS 账本 + 双臂 Box-SDF CBF + CFMs U 形避障 | 修复超臂展夹爪脱离至 **`0.000 mm`**、消除矩形平面 CBF 鞍点停滞、双臂 20/20 提速 **`51.6%`**、CFMs U 形 **`100/100`** 零死锁 |
| **第 7～8 周** | Franka Panda 7-DOF + 双 RGB-D + ROS 2 + Mini-Safe-RAX + 总控融合 | 双视角 122,372 点无真值定位带盖水杯误差 **`1.9 mm`**、ROS 2 接入 CRoSS 遮挡悬停、Mini-Safe-RAX `2.5 s` 三轮封存（`95%`）、统一布局适配三套引擎、全量 **79/79** 测试验收 |
