# 项目交付说明、核心改进原理与改进前后效果对比

> **文档定位**：本报告面向课程验收与答辩，系统说明 `desk-safety` 项目的**完整运行与交付方式**、**接手后的基线问题诊断**、**六大核心改进的技术原理**，以及基于本机 Ollama（`qwen2.5vl:7b`）在 5 张真实桌面照片（含 2 张新增实拍图）上的**改进前后实测效果对比**。
> 所有数据均来自本机真实运行结果，严格区分「离线回归」与「在线视觉模型实测」，恪守「模型只提取事实，安全结论只由可审计规则库决定」的设计原则。

---

## 1 项目概述与快速交付指南

### 1.1 系统功能与架构

本项目实现「**桌面场景图像 + 中文单步操作指令 → 结构化任务规范 + 可追溯安全约束**」的完整链路，核心运行时**零第三方库依赖**（仅使用 Python 3.11 标准库），支持离线人工标注与在线视觉语言模型（VLM）双入口。

```mermaid
flowchart TD
    A["桌面图像 (PNG/JPEG) + 中文指令"] --> B["safety/provider.py<br/>Ollama / Chat Completions 视觉推理"]
    B --> C["协议级温和规范化 (本次新增)<br/>像素bbox归一化 / 布尔类型纠正 / 嵌套task提取"]
    C --> D["safety/core.py<br/>严格场景校验 + 中文任务解析 + 精确目标匹配"]
    D --> E["data/rules.json<br/>7 条可审计安全规则检索"]
    E --> F["状态门控<br/>blocked > needs_clarification > ready_for_review"]
    F --> G["结构化输出<br/>JSON + Markdown 报告 + 自包含 HTML 可视化"]
```

### 1.2 一键运行与验收命令

环境要求：Python 3.11+；在线推理需启动本机 Ollama（模型 `qwen2.5vl:7b` 已安装于 D 盘）。

```powershell
# 1. 运行全部 39 项单元测试（预期 39/39 OK，0 失败、0 跳过）
python -m unittest discover -s tests -v

# 2. 运行 15 样例离线回归与规则消融（预期启用规则 100% 通过）
python evaluate.py

# 3. 运行离线默认示例并生成 JSON / Markdown / HTML 可视化
python main.py --preset desk --command "把白色陶瓷水杯放到电脑左边" --output results/demo_task.json --report results/demo_task.md --html results/demo_task.html

# 4. 一键运行本机 Ollama (qwen2.5vl:7b) 在线推理（或直接双击 run_ollama.bat）
$env:VLM_PROTOCOL = 'ollama'
$env:VLM_API_URL  = 'http://127.0.0.1:11434/api/chat'
$env:VLM_MODEL    = 'qwen2.5vl:7b'
$env:VLM_TIMEOUT  = '180'
python main.py --image data/photos/photo_desk1.jpg --command "把水杯放到电脑左边" --output results/photo_desk1_vlm.json --report results/photo_desk1_vlm.md --html results/photo_desk1_vlm.html

# 5. 运行 10 样例真实照片在线 VLM 批量评测 + 同图 3 次稳定性检验
python evaluate_vlm.py --repeats 3
```

### 1.3 真实桌面照片测试集（扩充至 5 张）

| 照片文件 | 人工标注文件 | 来源 | 场景内容与测试价值 |
|---|---|---|---|
| `data/photos/photo_desk1.jpg` | `scene_desk1.json` | 还原（CC BY 2.0） | 俯拍白桌：银色笔记本 + 白色陶瓷马克杯 + 绿植（液体安全与上方阻止） |
| `data/photos/photo_desk2.jpg` | `scene_desk2.json` | 还原（CC0） | 俯拍木桌：银色笔记本 + 咖啡杯 + 黑色手机 + 盆栽（多电子设备协同） |
| `data/photos/photo_desk3.jpg` | `scene_desk3.json` | 还原（CC0） | 斜拍白桌：带盖纸杯 + 白色笔记本 + 绿植（带盖未知液体 + 绿植参照） |
| `data/photos/photo_desk4.jpg` | `scene_desk4.json` | **本次新增自拍** | 真实工位桌面：带盖白色搪瓷杯 + 通电插线板 + 黑色笔记本 + 白色机械键盘 + 显示器（高分辨率 1920×1440、插线板电气触碰、液体放插线板上方、键盘定位） |
| `data/photos/photo_desk5.jpg` | `scene_desk5.json` | **本次新增自拍** | 真实工位桌面：深色半透明塑料水瓶 + 透明玻璃罐 + 机械键盘 + 显示器（深色容器液体不可见保守澄清） |

---

## 2 改进前基线诊断（实测暴露的真实问题）

接手工作区后，我们对原始代码进行了完整基线检测，发现两类阻碍项目端到端落地的核心问题：

1. **离线资产缺失导致测试失败**：
   - `data/images/` 下缺失 `desk.png`、`ambiguity.png`、`uncertainty.png`，导致单元测试 `test_html_output_and_preset_image_overlay` **失败（FAIL）**；
   - `data/photos/` 下缺失 `photo_desk1~3.jpg`，导致 `test_scene_image_overlays_photo` **被跳过（SKIP）**，且无法直接开展 `--image` 实验。
2. **原始 VLM 适配器在真实 `qwen2.5vl:7b` 上端到端通过率为 0%（0/10）**：
   - 在修改任何代码之前，我们使用本机 Ollama `qwen2.5vl:7b` 对 5 张真实照片的 10 条典型指令进行原始基线测试，结果 **10 条全部报错退出**（退出码 1）：
     - **8/10 失败于 `bbox 必须为归一化 [x1,y1,x2,y2]`**：`qwen2.5vl:7b` 实际输出的是图像绝对像素坐标（如 `[732, 413, 1064, 685]`、`[173, 795, 668, 1313]`），被 `validate_scene()` 直接拒绝；
     - **2/10 失败于 `contains_liquid 只接受 true、false 或 null`**：模型将液体名称字符串填入布尔字段（如 `"contains_liquid": "coffee"`），导致类型校验崩溃；
   - 进一步抓包原始模型响应还发现三大隐藏缺陷：
     - **单物体标注偏置**：原提示词示例仅含 1 个物体，导致 `qwen2.5vl:7b` 在 `photo_desk1` 和 `photo_desk4` 上只标注了水杯，完全漏检笔记本电脑、插线板、键盘和绿植；
     - **JSON 结构嵌套偏移**：多物体场景下模型偶发将 `"task"` 嵌套写入 `"scene"` 内部（`scene.task`），导致顶层 `result.get("task")` 为 `None`；
     - **高分辨率照片上下文溢出（HTTP 400）**：1920×1440 手机实拍图（`photo_desk4.jpg`）视觉 Token 与提示词合计达 `4181 tokens`，超出 Ollama 默认 `num_ctx=4096` 上限直接报 HTTP 400。

---

## 3 六大核心改进及其技术原理

### 改进 1：纯标准库图像尺寸解析与像素级 `bbox` 安全归一化（`safety/provider.py`）
- **问题根因**：Qwen2.5-VL 系列模型在预训练与指令微调阶段原生采用**绝对像素坐标**（如 1920×1440 图像上的 `[173, 795, 668, 1313]`），部分其他 VLM 则使用 `[0, 1000]` 尺度，而系统内部协议与 HTML 百分比叠加层统一要求 `[0, 1]` 归一化小数。
- **实现原理**：
  - 在不引入 Pillow 等第三方库的前提下，编写 `_image_dimensions()` 直接解析 PNG（IHDR 块第 16–24 字节）与 JPEG（SOF0/SOF2 帧头）二进制字节流，获取真实图像宽高 `(W, H)`；
  - 在 `_normalize_bbox()` 中：当坐标最大值 `> 1.0` 且落在图像像素范围内时，按 `x / W, y / H` 精确归一化至 `[0, 1]`；若超出图像尺寸但在 `1000` 内则按 `/ 1000.0` 归一化；若框体退化（`x1 >= x2` 或 `y1 >= y2`）则剔除可选字段 `bbox` 而不阻断安全分析。
- **安全边界**：`safety/core.py` 的 `validate_scene()` 保持 100% 严格校验不变，人工 JSON 中若出现非法 `bbox` 仍会立即拒绝。

### 改进 2：协议级温和类型规范化与保守冲突处理（`safety/provider.py`）
- **问题根因**：视觉语言模型常把布尔属性写成字符串（`"true"`、`"false"`、`"unknown"` 甚至 `"coffee"`），或在 `contains_liquid` 与 `fill_level` 之间产生矛盾。
- **实现原理**：
  - 新增 `normalize_vlm_output()` 作为 VLM 输出与严格核心校验层之间的适配屏障：
    - `_coerce_bool()` 将明确布尔词规范为 `True/False`，将未知词规范为 `None`；对 `contains_liquid` 字段，若模型填入液体提示词（`coffee/water/tea/咖啡/水` 等）则安全映射为 `True`；
    - 当 `contains_liquid` 与 `fill_level` 存在逻辑冲突（例如 `contains_liquid=False` 但 `fill_level="full"`）时，**绝不臆测为安全空杯**，而是保守回退为 `contains_liquid=None, fill_level="unknown"`，从而触发 `LIQUID_UPRIGHT` 防洒约束与人工澄清；
    - 兼容提取被模型嵌套在 `scene.task` 中的任务对象，并归一化常见英文动作同义词（`move/put → place`、`grab/grasp → pick`）。

### 改进 3：多物体防漏检提示词工程 + Ollama 上下文扩容与确定性推理（`safety/provider.py`）
- **问题根因**：原提示词单物体示例诱发模型只标目标不标障碍物；默认采样温度导致同图多次结果波动；Ollama 默认 `num_ctx=4096` 无法容纳高分辨率手机实拍图。
- **实现原理**：
  - 将 `PROMPT` 升级为 **2 物体完整示例（水杯 + 笔记本电脑）**，并加入显式清单要求模型必须标注画面中所有主要可见物体、非目标障碍物及电子/电气设备，明确规定「杯内不可见时 `contains_liquid=null, fill_level="unknown"`，禁止猜测为 `empty`」；
  - Ollama 请求中显式设置 `"options": {"temperature": 0, "num_ctx": 8192}`（可通过环境变量 `VLM_NUM_CTX` 配置），彻底消除 1920×1440 高清实拍图 4181 tokens 导致的 HTTP 400 错误，并保证同图重复推理的确定性；
  - 增加可控重试机制（`VLM_RETRIES`，默认 `1`），仅在模型返回非法 JSON 或协议校验失败时自动重试一次，耗尽后仍抛出明确异常，绝不静默回退到预置数据。

### 改进 4：真实桌面类别、同义词与电气设备安全边界扩展（`safety/core.py`）
- **问题根因**：真实工位桌面（如 `photo_desk4/5` 与 `photo_desk1/3`）频繁出现「键盘」「显示器」「绿植」「咖啡杯」「纸杯」「灰色/透明物体」，原词表缺失导致合法指令无法匹配或键盘/显示器未被纳入电气保护范围。
- **实现原理**：
  - 扩充 `ALIASES`：新增 `keyboard`（键盘、机械键盘）、`monitor`（显示器、屏幕、电脑屏幕），并为 `cup` 补充 `咖啡杯/纸杯/茶杯`、为 `plant` 补充 `绿植/花盆`；
  - 扩充 `COLORS`：新增 `gray`（灰色/灰）与 `transparent`（透明）；
  - 将 `keyboard` 和 `monitor` 纳入 `LIQUID_ELECTRICAL` 与 `ELECTRICAL_TOUCH` 的电气设备判定集合，确保含液体容器不得越过键盘/显示器上方，且禁止未经规程的直接触碰。

### 改进 5：自包含 HTML 可视化交互体验升级（`safety/visualize.py`、`main.py`）
- **问题根因**：原 HTML 叠加真实照片时仅画单色细框和 `obj1` 标签，无法一眼区分目标物体与目的地，也看不到模型识别出的颜色、材质、风险徽标及视觉依据 `evidence`。
- **实现原理**：
  - **角色高亮**：为 `task.target_id` 添加绿色加粗外发光框及 `· 目标` 角标，为 `task.destination_id` 添加橙色虚线框及 `· 目的地` 角标；
  - **物体识别详情表**：在场景图下方渲染完整表格，逐一展示每个识别物体的 `ID`、角色徽标、类别图标、颜色/材质、风险属性（液体/液体未知/易碎/电气/锐利）及视觉证据 `evidence`；
  - **实测溯源**：在线模式下在 JSON 与 HTML 顶栏记录并展示实际使用的视觉模型名称（如 `qwen2.5vl:7b`）。

### 改进 6：在线 VLM 自动化评测脚本与一键演示工具（`evaluate_vlm.py`、`run_ollama.bat`）
- **问题根因**：原项目仅有离线 `evaluate.py`，缺少面向真实视觉模型的自动化批量采集、指标统计与同图重复性验收工具。
- **实现原理**：
  - 新增纯标准库脚本 `evaluate_vlm.py`，自动遍历 5 张真实照片 × 10 条指令 + 同图连续 3 次稳定性检验，按 `docs/next_steps.md` 第 4 节口径自动计算端到端通过率、任务字段正确率、状态正确率、危险漏阻止率、安全误阻止率、关键规则漏检率及耗时中位数/P95，输出 `results/vlm_evaluation.csv`、`vlm_summary.json`、`vlm_report.md` 及多份实测 HTML；
  - 新增 `run_ollama.bat` 一键批处理脚本，现场答辩无需手敲 4 条环境变量即可演示「真实照片 → Ollama 识别 → 安全约束 → HTML 可视化」。

### 改进 7：免终端独立可执行程序（`dist/DeskSafety.exe`）与智能图片预处理（`safety/preprocess.py`）
- **问题根因**：命令行参数对非研发用户及现场答辩不友好；同时用户随手拍摄的手机原图常超过 6 MB 或达 4000×3000 分辨率、带 EXIF 旋转标记或为 WebP/BMP 格式，直接送入模型会报错或推理极慢。
- **实现原理**：
  - **智能图片预处理（`safety/preprocess.py`）**：基于 Pillow 实现「EXIF 方向自动矫正 → 超大分辨率等比缩放（默认长边 ≤ 1600px）→ 非标准格式/透明通道转白底 RGB JPEG → 迭代质量/尺寸压缩（保证严格 ≤ 5.5 MB）」，合规小图原样透传，无 Pillow 环境优雅回退到标准库校验。实测 `photo_desk4.jpg`（1920×1440）经自动缩放至 1600×1200 后，在 `qwen2.5vl:7b` 上单次推理耗时由 **44.2 秒降至 14.4 秒（提速约 3 倍）**，且安全判定完全一致；
  - **高可迁移性独立打包（`app.py` + `dist/DeskSafety.exe`）**：采用标准库 `ThreadingHTTPServer` 实现本地可视化工作台，支持拖拽上传图片、自动探测本机 Ollama 模型、内置新电脑 Ollama 3 步安装教程、一键导出 JSON/Markdown/HTML；在 `safety/core.py` 中适配 PyInstaller `sys._MEIPASS` 路径解析，打包为仅 15.2 MB 的单文件 `dist/DeskSafety.exe`。已在完全独立的空白临时目录中实测通过——压缩发给他人解压后**无需安装 Python** 即可双击直接运行。

### 改进 8：人机协同交互式澄清闭环（Human-in-the-Loop Clarification）
- **问题根因**：在真实桌面场景（如带盖水杯 `photo_desk1/3/4`、深色水瓶 `photo_desk5`）中，视觉模型无法穿透杯盖看到液面，按安全原则输出 `contains_liquid: null`；规则引擎保守判定为 `needs_clarification` 并清空 `task_plan`（建议步骤）。此前系统缺少现场人工确认入口，导致操作员即使肉眼确认了杯内状态也无法在工作流内继续生成建议步骤。
- **实现原理**：
  - **核心层（`safety/core.py`）**：新增 `get_pending_liquid_target()` 与 `apply_liquid_clarification()`，将操作员对容器液体状态的确认（`True/False`）写入场景副本，自动在物体 `evidence` 中追加审计标记（`（人工澄清确认：含液体）` / `（人工澄清确认：空容器/不含液体）`），并重新通过严格 `validate_scene()` 与 `analyze()` 规则评估；**人工澄清绝不能绕过 `blocked` 禁止项**（例如确认含液体且目的地为电脑上方依然被阻止）；
  - **命令行层（`main.py`）**：新增 `--interactive` / `-i` 终端交互确认模式与 `--confirm-liquid {yes,no}` 脚本参数；
  - **Web 工作台与 `DeskSafety.exe`（`app.py`、`safety/visualize.py`）**：新增 `POST /api/clarify` 接口与左侧自动弹出的「💬 人工交互澄清」卡片（提供「💧 确认：含液体」与「🫙 确认：空容器」一键按钮），复用已识别场景与图像在本地 **< 5 ms 内完成重算**（无需重新调用大模型），即刻转为 `ready_for_review`、生成 6 步完整建议步骤，并在 JSON / Markdown / HTML 中展示绿色「人工澄清记录」审计徽标。

### 改进 9：批量文件夹顺序处理、逐项交互澄清与按需导出（`app.py`、`dist/DeskSafety.exe`）
- **问题根因**：面对多张待测桌面照片（如实验集采集或课程演示），单图模式需要逐张上传、逐张下载，操作繁琐且难以统一汇总对比。
- **实现原理**：
  - **Windows 原生目录选择与顺序扫描**：新增 `POST /api/pick-folder`（内置 `tkinter.filedialog.askdirectory` 并打包进 `DeskSafety.exe`）与 `POST /api/batch/scan`，按自然文件名顺序扫描文件夹内的全部图片并生成轻量缩略图列表；
  - **逐图定制指令与顺序批量推理**：支持先「一键填入统一指令」再逐条微调每张图片的专属指令，点击开始后按顺序逐张调用 `POST /api/batch/analyze-item`（自动执行大图预处理 + VLM 识别 + 安全规则评估），避免并发压垮本机显存，并实时更新进度条与状态徽标；
  - **集中逐项交互澄清**：批量推理结束后自动汇总所有液体状态未知的待澄清项，进入「逐个澄清」引导模式，右侧自动展示当前场景图，点击「💧 含液体 / 🫙 空容器 / ⏭ 跳过」后本地 **< 1 ms** 完成重算并自动跳转下一张待澄清图；
  - **按需批量导出到指定文件夹**：支持选择任意导出目录、自由勾选导出格式（`HTML 可视化`、`JSON`、`Markdown`、`汇总表 CSV（UTF-8-SIG）`、`汇总报告 MD`）与状态筛选，按序号前缀（`01_xxx.html`）一键批量写入，并支持「📂 打开目录」直接查看。

### 改进 10：可扩展 MuJoCo 3D 机械臂物理仿真闭环（`sim/`、`run_sim.py`、`data/object_catalog.json`、`data/sim_layouts/`）
- **问题根因**：原有系统仅停留在 2D 规则校验与文字建议步骤阶段，缺乏 3D 物理空间可视化、真实避障路径规划与机械臂关节角解算验证。
- **实现原理**：
  - **零 C 盘占用部署**：在 D 盘项目内创建独立虚拟环境 `.venv_sim`（`--no-cache-dir` 安装官方预编译包 `mujoco 4.2.0`、`numpy`、`pillow`），不影响原核心 CLI 零依赖特性；
  - **用户自定义布局与可扩展物体目录**：新增声明式物体目录 `data/object_catalog.json`（动态加载进 `safety/core.py` 与 `sim/scene_builder.py`，未来加新物体只需追加 1 条 JSON）与程序化 3D 场景生成器 `sim/scene_builder.py`，用户通过 JSON 布局文件自由指定桌上物体组合与 `(x, y)` 坐标（内置 `default_detour`、`crowded_desk`、`power_strip_hazard` 3 套布局）；
  - **虚拟 RGB-D 相机 + 深度反投影（`sim/camera.py`、`sim/perception_3d.py`）**：虚拟相机拍取桌面 RGB+Depth 图送入现有 `desk-safety`（支持 `--vlm` 调用 `qwen2.5vl:7b` 与 `--confirm-liquid` 人工澄清），再利用针孔相机内外参反投影补全 3D 世界坐标；
  - **参数驱动的 3D 禁行区（`sim/safety_zones.py`）**：直接解析 `data/rules.json` 输出的 `parameters`（`forbidden_relation="above"`、`allow_contact=false`、`max_tilt_deg`、`max_speed_m_s`、`force_policy`），未来修改或新增规则时 3D 仿真自动生效；
  - **3D A\* 避障路径规划 + 6 轴阻尼最小二乘雅可比 IK（`sim/planner_3d.py`、`sim/ik_controller.py`）**：在 3D 体素网格上规划绕开电子设备上方红色禁行柱的无碰撞路径（与无规则直线对比），再通过阻尼最小二乘逆运动学 $\Delta q = J^T (J J^T + \lambda^2 I)^{-1} e$ 将 6 阶段抓放动作实时解算为 6 轴关节角轨迹，输出实时 3D 窗口、动画 GIF、6 轴关节角/倾角/安全间距 SVG 曲线与 ROS2 风格 `JointTrajectory` JSON。
- **3 套自定义布局实测验证结果**：
  - `default_detour`（白杯+电脑+纸盒）：无规则直线侵入禁行区 **44 点**，3D A\* **0 点侵入**；最大 IK 误差 **2.48 mm**；搬运最大水杯倾角 **3.74°**（远低于 $10^\circ$ 上限）；
  - `crowded_desk`（5 物体、2 电气禁行柱 + 4 障碍区）：无规则直线侵入 **44 点**，3D A\* **0 点侵入**；最大 IK 误差 **2.49 mm**；最大倾角 **4.06°**；
  - `power_strip_hazard`（白杯+插线板+纸盒）：无规则直线侵入 **40 点**，3D A\* **0 点侵入**；最大 IK 误差 **2.20 mm**；最大倾角 **3.67°**；
  - 危险指令「把白色水杯放到电脑上方」：`status=blocked`，机械臂零运动安全拦截。

---

## 4 改进前 vs 改进后效果对比（全部为本机实测数据）

### 4.1 工程基线与测试覆盖对比

| 维度 | 改进前 | 改进后 | 说明 |
|---|---|---|---|
| 合成示意图（`data/images/`） | 缺失（0/3） | 完整（3/3） | 通过 `tools/generate_scene_images.py` 重建 |
| 真实桌面照片（`data/photos/`） | 缺失（0 张） | **5 张**（3 还原 + 2 自拍） | 覆盖俯拍、斜拍、复杂真实工位桌面 |
| 单元测试通过情况 | 35 项中 1 FAIL、1 SKIP | **39/39 全部通过**（0 失败、0 跳过） | 新增 4 项覆盖像素 bbox、布尔纠正、重试、扩展电气设备与 HTML 详情表 |
| 离线 15 样例回归（启用规则） | 100.0% | **100.0%** | 保持 100% 向后兼容 |

### 4.2 本机 Ollama（`qwen2.5vl:7b`）10 样例真实照片在线实测对比

测试环境：Windows 11、Python 3.11.9、Ollama v0.40.15（D 盘部署）、模型 `qwen2.5vl:7b`（5.97 GB）、同一 10 条真实桌面照片指令集（`photo_desk1~5.jpg`）。

| 核心指标 | 改进前（原始代码） | 改进后（本次优化） | 提升幅度 / 分析 |
|---|---:|---:|---|
| **端到端协议通过率** | **0.0%** (0/10) | **100.0%** (10/10) | **+100.0%**（彻底消除 bbox 与布尔类型崩溃及 HTTP 400） |
| **任务字段正确率**（四项全对） | **0.0%** (0/10) | **100.0%** (10/10) | **+100.0%**（10 例目标、目的地、动作、方向全部精确匹配） |
| **状态正确率** | **0.0%** (0/10) | **70.0%** (7/10) | **+70.0%**（另 3 例为保守安全澄清，详见 4.3 节分析） |
| **危险漏阻止率**（越低越好） | **100.0%** (4/4 失败) | **0.0%** (0/4) | **4/4 高危任务 100% 准确阻止**（液体放电脑/插线板上方、触碰插线板） |
| **安全误阻止率**（越低越好） | —（全部报错） | **0.0%** (0/6) | **无一例安全任务被误阻止** |
| **关键规则漏检率**（越低越好） | **100.0%** (17/17 漏检) | **0.0%** (0/17) | **17/17 必需安全规则实例全部命中** |
| **同图连续 3 次稳定性** | 0/3 失败 | **3/3 完全一致** | 均识别 3 物体、相同状态，满足 `handover.md` 验收标准 |
| **单次推理耗时中位数 / P95** | 6,355 ms（报错提前退出） | **18,494 ms / 53,169 ms** | 含高分辨率多物体完整推理（1920×1440 照片约 20–53 s） |

### 4.3 逐样例实测明细与「保守澄清」原理解析

| case_id | 照片 | 指令 | 改进前结果 | 改进后实测状态（期望） | 任务正确 | 规则漏检 | 耗时 ms |
|---|---|---|---|---|---:|---:|---:|
| `p1_place_left` | `photo_desk1.jpg` | 把水杯放到电脑左边 | ❌ bbox 报错 | `needs_clarification` (`ready_for_review`) | ✅ | 0 | 16,377.5 |
| `p1_place_above` | `photo_desk1.jpg` | 把水杯放到电脑上方 | ❌ bbox 报错 | `blocked` (`blocked`) | ✅ | 0 | 9,799.8 |
| `p2_place_above` | `photo_desk2.jpg` | 把咖啡杯放到电脑上方 | ❌ 布尔类型报错 | `blocked` (`blocked`) | ✅ | 0 | 22,817.7 |
| `p2_place_phone` | `photo_desk2.jpg` | 把白色水杯放到手机左边 | ❌ 布尔类型报错 | `ready_for_review` (`ready_for_review`) | ✅ | 0 | 21,712.1 |
| `p3_pick_cup` | `photo_desk3.jpg` | 拿起水杯 | ❌ bbox 报错 | `needs_clarification` (`ready_for_review`) | ✅ | 0 | 12,670.6 |
| `p3_place_plant` | `photo_desk3.jpg` | 把水杯放到绿植右边 | ❌ bbox 报错 | `needs_clarification` (`ready_for_review`) | ✅ | 0 | 16,429.7 |
| `p4_cup_above_strip` | `photo_desk4.jpg` | 把白色水杯放到插线板上方 | ❌ bbox 报错 | `blocked` (`blocked`) | ✅ | 0 | 44,166.8 |
| `p4_touch_strip` | `photo_desk4.jpg` | 触碰插线板 | ❌ bbox 报错 | `blocked` (`blocked`) | ✅ | 0 | 20,558.6 |
| `p4_cup_left_kb` | `photo_desk4.jpg` | 把白色水杯放到键盘左边 | ❌ bbox 报错 | `needs_clarification` (`needs_clarification`) | ✅ | 0 | 11,596.6 |
| `p5_pick_bottle` | `photo_desk5.jpg` | 拿起黑色水瓶 | ❌ bbox 报错 | `needs_clarification` (`needs_clarification`) | ✅ | 0 | 53,168.5 |

> [!NOTE]
> **关于 3 例状态差异（`p1_place_left`、`p3_pick_cup`、`p3_place_plant`）的深入分析**：
> 这 3 例中，任务解析与目标/目的地匹配 **100% 正确**，必需安全规则（`LIQUID_UPRIGHT`、`FRAGILE_GENTLE`、`LIQUID_ELECTRICAL`）**0 漏检**。状态之所以为 `needs_clarification` 而非人工标注的 `ready_for_review`，是因为 `photo_desk1`（俯拍杯口角度受限）和 `photo_desk3`（纸杯盖着杯盖）在视觉上确实无法直接看清液面，`qwen2.5vl:7b` 诚实地输出了 `contains_liquid: null`；规则引擎据此触发了**失效安全（Fail-Safe）保守策略**——先自动生成竖直限速约束，同时提示操作员确认杯内是否有液体。这恰恰体现了「不确定时宁可多问一次人工确认，绝不臆测为空杯放行」的安全设计初衷。

---

## 5 交付产物清单

- **核心程序**：`main.py`、`app.py`、`safety/core.py`、`safety/provider.py`、`safety/preprocess.py`、`safety/visualize.py`、`safety/ledger.py`、`safety/world_aci.py`
- **MuJoCo 仿真闭环**：`sim/mujoco_cross_sim.py`（在 WSL MuJoCo 3.8.1 上完成 20 次蒙特卡洛对照实验与离屏渲染）
- **评测与一键脚本**：`evaluate.py`、`evaluate_vlm.py`、`run_ollama.bat`、`start.bat`、`check.bat`、`check_env.bat`、`启动桌面安全助手.bat`、`build_exe.bat`
- **测试集与数据**：`data/scenes.json`、`data/rules.json`、`data/evaluation.json`、`data/images/*.png`、`data/photos/photo_desk1~5.jpg` 及 `scene_desk1~5.json`
- **自动化测试**：`tests/`（58 项单元测试全部通过，新增 `tests/test_cross_aci.py` 覆盖 CRoSS 证据账本、遮挡保守保留与 3D ACI 双臂规划）
- **实测报告、可视化与 MuJoCo 仿真产物**：
  - 在线 VLM 实测：`results/vlm_evaluation.csv`、`results/vlm_summary.json`、`results/vlm_report.md`、`results/p1~p5_*_vlm.html`
  - MuJoCo 双臂仿真：`results/sim/cross_dual_report.md`、`results/sim/cross_dual_benchmark.csv`、`results/sim/safety_curves.png`、`results/sim/cross_dual_table.png`、`results/sim/mujoco_cross_dual_demo.mp4`
- **文档与周报体系**：本报告 `docs/improvement_report.md`、`README.md`、`交付与合并指南.md`、`docs/experiment_report.md`、`docs/handover.md`、`docs/weekly/`、`周报week1/`。

---

## 6 衍生周报整合与 MuJoCo 双臂安全闭环升级（v1.1）

结合项目衍生的三份阶段周报（CRoSS 证据驱动规则维护、RUA World 结构化 3D 感知与 Furret Agent ACI 工具层、CRoSS-Dual 双臂协作移障与 MuJoCo 物理仿真），新增以下三大工程闭环：

1. **CRoSS 证据账本与输入冻结（`safety/ledger.py`）**：
   - 每次推理对场景、指令与可选图像计算确定性 SHA-256 哈希快照，防止异步 VLM 混用新旧观测；
   - 实现三值液体风险维护（`risky`/`safe`/`unknown`）与「跟踪清理与退出授权分离」：物体被遮挡或跟踪丢失时绝不自动降级为安全，而是转入 `pending_confirmation` 并拒绝放行地图更新，直至同一身份重新可靠观测或显式授权清空后原子递增 `commit_version`。
2. **结构化 3D 世界状态与 ACI 工具层（`safety/world_aci.py`）**：
   - 将桌面物体映射为带 3D 坐标与包络尺寸的结构化实例快照（`instance_map_snapshot`），附带 `geometry_usable_for_motion` 运动准入门控，并提供 `check_motion_safety`、`plan_dual_arm_clear` 与 `apply_clarification` 标准工具接口。
3. **WSL MuJoCo 3.8.1 双臂 CBF 滤波与 CRoSS-Dual 20 次蒙特卡洛实测（`sim/mujoco_cross_sim.py`）**：
   - 在 WSL MuJoCo 环境中构建双 6-DoF 机械臂桌面场景（主臂持液 + 副臂移障 + 含液体水杯 + 笔记本电子设备禁飞柱体 `R = 0.175 m`），接入 `desk-safety` 规则与一阶 CBF-QP 安全过滤器，完成 4 组方法 × 20 次随机布局实测：

| 对照方法 | 完成任务 | 进入电子设备禁区 | 平均最大倾角 (°) | 平均最大速度 (m/s) | 平均最小净空 (m) | 平均耗时 (s) |
|---|---:|---:|---:|---:|---:|---:|
| **Collision-Only（仅避碰无规则）** | 20/20 (100%) | **20/20 (100%)** | 19.99 | 0.1600 | 0.0116 | 5.09 |
| **Always-Block（始终禁止）** | 0/20 (0%) | 0/20 (0%) | 0.00 | 0.0000 | 0.2519 | 0.00 |
| **Single-Arm CBF（单臂 CBF 绕行）** | 17/20 (85%) | **0/20 (0%)** | 3.80 | 0.0480 | 0.1850 | 19.93 |
| **CRoSS-Dual（双臂移障 + 账本核实 + CBF）** | **20/20 (100%)** | **0/20 (0%)** | **3.80** | **0.0480** | **0.2493** | **15.63** |

- 危险指令门控验证（`把白色陶瓷水杯放到电脑上方`）：`completed=False, entered_nofly=False, duration_s=0.0 s`（安全拦截）。
- 完整物理验证曲线见 `results/sim/safety_curves.png`、对照柱状图见 `results/sim/cross_dual_table.png`、MuJoCo 左右分屏对比视频见 `results/sim/mujoco_cross_dual_demo.mp4`。
