# 分支改进说明、交互使用与合并评审指南（`feat/mujoco-3d-sim_2-lzh`）

> 本分支基于 `main` (`v1.0.0`) 演进，新增了 **扩充版安全规则库（11 条）**、**多步任务原子级安全预检**、**锋利物品手柄抓取与运动前人工确认**、**MuJoCo 3D 机械臂抓放物理仿真** 以及 **3D 可视化桌面布局与旋转编辑器**。
>
> 本文档面向队友评审使用，清晰列出了**做了哪些改进**、**哪些模块可以按需合并到 `main`**、**图形交互界面怎么用**以及**如何一键拉取测试**。

---

## 一、相对 `main` (`v1.0.0`) 做了哪些核心改进？

### 1. 核心安全规则与语义引擎升级（纯标准库、零第三方依赖）
| 改进项 | 修改文件 | 具体效果 |
|---|---|---|
| **规则库扩充（7 条 → 11 条）** | `data/rules.json`、`safety/core.py` | 新增 4 条硬约束规则：<br>• `STACK_ON_FRAGILE`：禁止在易碎品（手办、水杯、陶瓷等）正上方堆叠；<br>• `STACK_UNSTABLE_SUPPORT`：目标底面超出承托物顶面 `> 8 mm` 时禁止堆叠；<br>• `SHARP_HANDLE_GRASP`：锋利物品强制仅抓手柄端并限速 `0.06 m/s`；<br>• `SHARP_CLEARANCE`：携带锋利物时禁止掠过电子设备与易碎品正上方（外扩 `0.16 m`）。 |
| **声明式物体目录与父子继承** | `data/object_catalog.json`、`safety/core.py` | 新增可扩展物体目录（15 类，含 `cup` 敞口杯、`lidded_cup` 带盖杯、`knife` 小刀、`scissors` 剪刀及自定义 `anime_figure` 手办）；支持 `parent_category`（如 `lidded_cup → cup`），桌面只有带盖水杯时说“把水杯放到…”可直接命中，敞口与带盖共存时仍严格报歧义不盲选。 |
| **斜向复合方位词 & 单字后缀** | `safety/core.py` | 支持 `左前方 / 右前方 / 左后方 / 右后方` 以及 `放在盒子上` 等自然中文表达。 |
| **锋利物品运动前人工确认闭环** | `safety/core.py` | 新增 `get_pending_sharp_target()` / `apply_sharp_confirmation()`，与带盖水杯的液体二次澄清共同构成双人机协同安全闭环。 |
| **多步有序任务拆解与原子级预检** | `safety/core.py` | 新增 `split_multistep_command()` / `analyze_sequence()`（单步 `analyze()` 100% 向后兼容）；支持 `"先把 A 放到 B 前面，然后把 C 放到 D 上面"`，运动前对全部子步骤做原子级校验，**任一步被 `blocked` 则整链零运动中止**。 |

### 2. MuJoCo 3D 机械臂物理仿真引擎（独立可选 `.venv_sim` 环境）
| 改进项 | 修改文件 | 具体效果 |
|---|---|---|
| **程序化 3D 场景与双色刀具建模** | `sim/scene_builder.py` | 根据 JSON 布局动态生成 6-DOF 机械臂 + 两指夹爪 + 桌面物体 MJCF；支持三轴旋转 `rot: [rx, ry, rz]`、旋转后 AABB 包围盒校验、自定义 `.stl/.obj` 网格、深色手柄+银色刀刃双色 `knife` / `scissors`。 |
| **参数驱动 3D 禁行区与 3D A\* 避障** | `sim/safety_zones.py`、`sim/planner_3d.py` | 直接读取 `rules.json` 参数自动生成红色 3D 禁行柱与障碍盒；26 邻域 3D A\* + 视线平滑 + 无规则直线对照组；支持 45° 斜向方位与非易碎物体顶面堆叠，越界/不可达时给出明确原因。 |
| **6-DOF DLS-IK + 偏航角自适应 + 防倾倒夹爪** | `sim/ik_controller.py` | 扩大夹爪全开内距至 `9.8 cm` 并先松爪再垂直退刀（彻底消除松爪带倒水杯）；抓长条/旋转物体时 `j6` 自动旋转对准**短边**夹持，抓刀具时自动偏移至**手柄端**；支持实时 3D 窗口 `[R]` 重演、`[Space]` 暂停。 |
| **防丢失提前落盘 & 独立结果归档** | `run_sim.py`、`sim/report_charts.py` | 首轮动画播完即刻原子写入 `demo.gif`、`report.html`、`trajectory.json`、`summary.json`、`camera.png` 至 `results/sim_<布局>_<时间戳>/`，随时关闭窗口不丢报告；支持多步任务连续执行与同图录制。 |

### 3. 3D 可视化桌面布局与自定义物品编辑器（纯离线网页，零前端依赖）
- 文件：[sim_editor.py](sim_editor.py) + 一键启动脚本 [启动布局编辑器.bat](启动布局编辑器.bat)
- 无需手改 JSON，打开即见 3D 桌面，支持左侧物品库一键部署、右侧物品树选中、**平移 (`W`) / 旋转 (`E`) 双模式 3D Gizmo 拖拽**、实时越界/重叠检测、以及弹窗新增自定义物体（参数模板或 `.stl/.obj` 导入）。

---

## 二、给队友的合并决策建议（如何往 `main` 合并）

本分支设计上严格保持**核心零依赖**与**仿真层解耦**，队友可根据项目整合需求选择以下两种合并方式：

| 模块分组 | 涉及文件 | 第三方依赖 | 合并建议 |
|---|---|---|---|
| **A. 核心规则与语义增强包** | `data/rules.json`、`data/object_catalog.json`、`safety/core.py`、`tests/test_core.py` | **无（纯 Python 标准库）** | **强烈建议优先合并到 `main`**；与原有 Web 工作台 / CLI / `DeskSafety.exe` 100% 兼容，离线 `evaluate.py` 15/15 全过。 |
| **B. MuJoCo 3D 仿真 + 3D 布局编辑器** | `sim/`、`run_sim.py`、`sim_editor.py`、`requirements-sim.txt`、`data/sim_layouts/`、`tests/test_sim.py`、`*.bat`、`docs/sim_tutorial.md` | `mujoco`、`numpy`、`pillow`（装在独立 `.venv_sim`，不影响原环境） | **建议整分支 PR 合并到 `main`**；未装 MuJoCo 时 `test_sim.py` 会自动跳过，不影响原有模块运行。 |

---

## 三、交互界面使用指南

### 界面 1：3D 桌面布局与自定义物品编辑器（`启动布局编辑器.bat`）
1. 双击根目录 **`启动布局编辑器.bat`**（或在终端运行 `python sim_editor.py`），浏览器自动打开纯离线编辑界面。
2. **部署物体（左侧栏）**：
   - 顶部提供 3 种水杯：`敞口水杯（有水）`、`敞口水杯（空杯）`、`带盖水杯（运动前触发二次澄清）`；
   - 下方为电脑、键盘、插线板、小刀、剪刀、手办、纸盒等，点击即可部署到桌中央空位；
   - 点击 **「➕ 新增自定义物品」** 可填尺寸/颜色/风险属性（或上传 SolidWorks 导出的 `.stl/.obj`），保存后自动写入 `data/object_catalog.json`。
3. **移动与旋转物体（中间 3D 视口）**：
   - 在右侧「物品树」或 3D 画面点击选中任意物体；
   - **平移模式（按 `W` 或点顶部「↔ 平移」）**：左键按住 **红 X / 绿 Y / 蓝 Z 箭头** 拖动单轴移动；
   - **旋转模式（按 `E` 或点顶部「🔄 旋转」）**：左键按住 **红 RX / 绿 RY / 蓝 RZ 旋转环** 拖动绕轴旋转（按住 `Shift` 每 `15°` 吸附），也可在右侧属性栏直接输角度或点 `Z +45° / +90° / 归零`；
   - 右键拖拽旋转 3D 视角，滚轮缩放；
   - 确认无红色 `⚠️` 重叠提示后，点顶部 **「💾 保存当前 JSON」**（或「另存为」）。

### 界面 2：一键运行自定义布局 3D 仿真（`运行自定义布局仿真.bat`）
1. 双击根目录 **`运行自定义布局仿真.bat`**；
2. 输入布局编号（例如选择 `LaoTang_desk2.json`）并回车；
3. 输入中文指令（支持单步、斜向方位、堆叠与多步连续指令，如：`"先把小刀放在牢唐手办前面，然后把手办放在盒子上面"`）；
4. **运动前二次确认**：遇到带盖水杯（液体未知）或小刀/剪刀（锋利边缘）时，机械臂会先暂停在终端提示输入 `y / n`，确认安全后才启动运动；
5. **3D 窗口交互**：左键旋转视角、右键平移、滚轮缩放；首轮演示结束即自动保存全部报告，按 **`R`** 键可无限次重演，按 **`Space`** 暂停/继续，随时关闭窗口退出。

### 界面 3：图像识别与批量安全工作台（`启动桌面安全助手.bat`）
- 与 `main` 分支一致，支持单图识别、大尺寸图片自动压缩预处理、网页一键二次澄清与文件夹批量导出。

---

## 四、本分支附带的代表性实测成果

本分支在 `data/sim_layouts/LaoTang_desk2.json`（含旋转 `-110.7°` 小刀、旋转 `-22.6°` 键盘、电脑、易碎手办、纸盒）上保留了 1 份完整的多步连续任务实测归档：

- **成果目录**：[`results/sim_LaoTang_desk2_20261224_114105/`](results/sim_LaoTang_desk2_20261224_114105/)（直接双击 `report.html` 在浏览器查看动画与曲线）
- **测试指令**：`"先把小刀放在牢唐手办前面，然后把手办放在盒子上面"`
- **实测指标**：
  - **步骤 1（锋利小刀安全移位）**：运动前通过锋利物人工确认 → 夹爪自动偏航 **`-20.7°`** 垂直抓握小刀手柄短边 → 放置误差 **`0.93 cm`**，落地倾角 **`0.19°`**，禁行区 **`0`** 侵入；
  - **步骤 2（易碎手办轻柔堆叠）**：实时读取最新坐标 → 轻柔夹持易碎手办平稳放上红色纸盒顶面（`z = 12.54 cm`）→ 放置误差 **`0.76 cm`**，落地倾角 **`0.02°`**，禁行区 **`0`** 侵入；
  - **全程**：共 `375` 步，最大 IK 误差 **`2.25 mm`**，全阶段最大倾角 **`4.73°`**。

---

## 五、队友一键拉取与复测步骤

```powershell
# 1. 拉取并切换到本分支
git fetch origin
git checkout -b feat/mujoco-3d-sim_2-lzh origin/feat/mujoco-3d-sim_2-lzh

# 2. 创建独立仿真环境（建议放在当前项目目录下，加 --no-cache-dir 不占 C 盘）
python -m venv .venv_sim
.\.venv_sim\Scripts\python.exe -m pip install --no-cache-dir -r requirements-sim.txt

# 3. 运行全量回归测试（预期：65 / 65 OK，离线 evaluate.py 100% OK）
.\.venv_sim\Scripts\python.exe -m unittest discover -s tests
.\.venv_sim\Scripts\python.exe evaluate.py

# 4. 推荐手动验证的 4 条典型场景指令
# (a) 两步连续任务 + 锋利物手柄抓取 + 手办盒顶堆叠（复现附带成果）
.\.venv_sim\Scripts\python.exe run_sim.py --layout data/sim_layouts/LaoTang_desk2.json --command "先把小刀放在牢唐手办前面，然后把手办放在盒子上面" --confirm-sharp yes --viewer --record

# (b) 易碎品/不稳定堆叠硬拦截（预期：status=blocked，机械臂零运动）
.\.venv_sim\Scripts\python.exe run_sim.py --layout data/sim_layouts/LaoTang_desk2.json --command "把小刀放在牢唐的手办上面" --confirm-sharp yes

# (c) 斜向复合方位（右后方）+ 旋转小刀偏航自适应抓取
.\.venv_sim\Scripts\python.exe run_sim.py --layout data/sim_layouts/LaoTang_desk2.json --command "把小刀放在牢唐的手办的右后方" --confirm-sharp yes --viewer --record

# (d) 启动 3D 可视化布局编辑器（体验 W 平移 / E 旋转 / 新增自定义物品）
.\.venv_sim\Scripts\python.exe sim_editor.py
```
