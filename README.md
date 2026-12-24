# 基于视觉语言模型与规则库的机械臂桌面操作任务解析及安全约束生成

本项目用 Python 代码完成单张桌面场景的物体属性校验、操作指令解析、目标匹配和安全约束生成，提供命令行入口、JSON 结果、Markdown 任务报告、自包含 HTML 可视化与实验程序。除打开 HTML 可视化外无需网页或本地服务：HTML 是静态文件，双击用浏览器打开即可，不启动任何后台服务。

原文件夹没有可运行源码，本项目依据《极限安全具身智能体.md》的已有工作记录重新实现。原始两份文档保持不变，副本在 docs/source。在线图片识别需要用户配置实际视觉模型（见 docs/model_service.md），预置场景和人工标注可直接离线运行；data/photos/ 另附 3 张自由许可真实桌面照片及人工标注。

## 文档导航（先读这四篇）

| 文档 | 解决什么问题 |
|---|---|
| [docs/improvement_report.md](docs/improvement_report.md) | **改进与交付报告**：完整交付说明、十大改进原理与 `qwen2.5vl:7b` 改进前后实测对比 |
| [docs/sim_tutorial.md](docs/sim_tutorial.md) | **3D 仿真全流程教程**：从新增物体、自定义桌面布局到运行 MuJoCo 仿真与获取 GIF/MP4/报告 |
| [docs/handover.md](docs/handover.md) | **承接说明**：接手后第一天做什么、每件事改哪个文件 |
| [docs/project_overview.md](docs/project_overview.md) | **项目综述**：项目是什么、做到什么程度、怎么跑 |
| [docs/file_index.md](docs/file_index.md) | **文件索引**：每个文件/目录干什么、该改哪里 |
| [docs/next_steps.md](docs/next_steps.md) | **后续完成**：还差什么、下一步怎么做、做到什么算完成 |

全部文档见 [docs/README.md](docs/README.md)（文档中心，按角色与目标查表）。

## 阅读与使用顺序

1. 按本说明运行默认示例，查看 results/demo_task.md、同名 JSON 与 results/demo_task.html（可视化）。
2. 阅读 docs/design.md 了解场景字段、规则与输出含义。
3. 用 data/photos/ 下的真实照片 + 人工标注跑一遍（见下方命令），或按 docs/model_service.md 接入视觉模型。
4. 按 docs/migration.md 修改自己的物体标注、规则或模型。
5. 运行测试和离线实验，再按 docs/experiment.md 采集真实图片实验（采集表模板 data/experiment_template.csv）。
6. 以 docs/experiment_report.md 为实验分析报告，docs/course_report.md 为课程报告框架，填写实际分工与真实结果；演示视频见 results/demo_video.mp4 与 docs/demo_video.md；后续排期与验收见 docs/next_steps.md。

## 环境与快速运行（支持免终端 EXE 与跨机迁移）

### 方式一：免终端图形化助手（推荐，支持压缩后直接发给他人使用）

项目已内置独立打包的 **`dist/DeskSafety.exe`**（单文件约 15 MB，已打包 Python、Pillow 与全部规则/预置数据，**对方电脑无需安装 Python**）与一键脚本 **`启动桌面安全助手.bat`**：

1. **已安装 Ollama 的电脑**：直接双击 `dist\DeskSafety.exe`（或双击 `启动桌面安全助手.bat`），程序会自动打开浏览器可视化工作台并检测本机 Ollama 模型：
   - **单图识别**：拖入任意桌面照片（超 5.5 MB 或超高分辨率会自动压缩矫正）、输入中文指令，遇到液体状态未知可一键人工澄清并生成建议步骤；
   - **批量文件夹处理**：切换到「📂 批量文件夹」标签，选择待测文件夹 → 逐图输入指令 → 顺序批量分析 → 逐个交互澄清 → 勾选需要的格式（HTML / JSON / Markdown / 汇总 CSV+MD）一键批量保存到指定目录。
2. **新电脑尚未安装 Ollama**：
   - 先前往 `https://ollama.com` 安装 Ollama（若 C 盘空间紧张，可先在系统环境变量设置 `OLLAMA_MODELS=D:\OllamaModels`）；
   - 打开终端执行 `ollama pull qwen2.5vl:7b` 拉取视觉模型并启动 Ollama；
   - 双击 `dist\DeskSafety.exe` 即可直接使用（软件界面右上角也内置了「📖 Ollama 安装配置教程」与「离线预置场景」模式，未装 Ollama 也可先体验全套规则与可视化）。

### 方式三：MuJoCo 3D 机械臂物理仿真闭环与 3D 布局编辑器（可选）

安装仿真依赖（推荐建在 D 盘独立环境 `.venv_sim`）：`pip install -r requirements-sim.txt`：
- **可视化 3D 桌面布局与新增物品**：双击 **`启动布局编辑器.bat`**（左侧物品库含敞口有水杯/敞口空杯/带盖水杯，右侧物品树点选物体拖动红 X/绿 Y/蓝 Z 三轴移动，支持新增参数化或 `.stl`/`.obj` 自定义物品并自动保存 JSON）；
- **一键运行自定义布局仿真**：双击 **`运行自定义布局仿真.bat`**（编号选布局、输入中文指令，带盖水杯自动在运动前触发二次澄清，3D 窗口支持按 `R` 重演、`Space` 暂停，并自动输出 GIF 与 HTML 报告）；
- 完整图文教程见 [docs/sim_tutorial.md](docs/sim_tutorial.md)。

### 方式二：命令行运行

只需 Python 3.11 或更新版本，全部核心程序与测试使用标准库，没有强制 pip 依赖（安装 Pillow 后自动启用大图压缩与 EXIF 矫正）。Windows 可双击 `start.bat` 或 `run_ollama.bat`。也可在 PowerShell 运行：

```powershell
python main.py --preset desk --command "把白色陶瓷水杯放到电脑左边" --output results/demo_task.json --report results/demo_task.md --html results/demo_task.html
```

其他系统把 `py -3.11` 替换为 `python`。运行结束后终端会输出完整 JSON；--output 与 --report 可省略。中文结果以 UTF-8 保存。相对路径以终端当前目录为准，包含空格的路径要加引号。指定输出文件已经存在时会覆盖它，请使用不同名称保留实验记录。

## 命令行用法

```powershell
# 列出预置场景和示例指令
py -3.11 main.py --list-scenes
# 正常任务
py -3.11 main.py --preset desk --command "把水杯放到电脑左边" --output results/normal.json --report results/normal.md
# 生成 HTML 可视化（可叠加合成场景图，双击浏览器打开）
py -3.11 main.py --preset desk --command "把水杯放到电脑左边" --html results/normal.html
# 应被阻止的风险任务
py -3.11 main.py --preset desk --command "把水杯放到电脑上方" --output results/blocked.json --report results/blocked.md
# 目标歧义，再尝试改为“拿起蓝色水杯”
py -3.11 main.py --preset ambiguity --command "拿起水杯"
# 液体未知、电气接触、刀具三种情况可分别测试（加 -i 可终端交互澄清，或用 --confirm-liquid yes/no）
python main.py --preset uncertainty --command "拿起水瓶" -i
python main.py --preset uncertainty --command "拿起水瓶" --confirm-liquid yes
# 读取自己的人工场景标注；示例文件可直接编辑
py -3.11 main.py --scene examples/scene.json --command "拿起白色水杯" --output results/manual.json
# 真实照片 + 人工标注，并把照片叠加进 HTML 可视化
py -3.11 main.py --scene data/photos/scene_desk1.json --scene-image data/photos/photo_desk1.jpg --command "把水杯放到电脑左边" --html results/photo_desk1.html
# 关闭规则，仅用于同一解析器的消融对照
py -3.11 main.py --preset desk --command "把水杯放到电脑上方" --no-rules
# 查看全部参数
py -3.11 main.py --help
```

--preset、--scene、--image 三选一；--command 必填，长度为 1—500 字。--list-scenes 单独使用。--output/--report/--html 均为可选，三者路径互不相同，且不能与输入文件相同；--scene-image 只能与 --scene 一起使用，仅用于 HTML 叠加。程序退出码 0 表示分析流程成功，包括返回 blocked 或 needs_clarification；自动化脚本需进一步检查 JSON 的 status。输入、文件或模型错误返回非零退出码，错误写入 stderr，不伪装成成功结果。

## 接入真实图片

支持 Ollama 原生 /api/chat 与兼容 Chat Completions 的视觉服务。模型必须支持图片。服务地址、模型名和密钥从环境变量读取，不自动下载模型、不加载 .env、不把密钥保存到代码。每次运行 main.py 都会读取当前环境配置。**完整的分步配置（含推荐模型、常见云端服务示例与排错）见 [`docs/model_service.md`](docs/model_service.md)。**

### 本机 Ollama

先自行启动 Ollama 并准备支持图片的模型。把下列模型名替换为实际已安装的名称，地址须为完整接口地址：

```powershell
$env:VLM_PROTOCOL = 'ollama'
$env:VLM_API_URL = 'http://127.0.0.1:11434/api/chat'
$env:VLM_MODEL = 'qwen2.5vl:7b'
python main.py --image data/photos/photo_desk1.jpg --command "把水杯放到电脑左边" --output results/photo01.json --report results/photo01.md --html results/photo01.html
# 或直接双击 run_ollama.bat，或运行在线 10 样例批量评测：
python evaluate_vlm.py --repeats 3
```

### 兼容视觉服务

```powershell
$env:VLM_PROTOCOL = 'chat_completions'
$env:VLM_API_URL = 'https://你的服务地址/v1/chat/completions'
$env:VLM_MODEL = '你的视觉模型名称'
$env:VLM_API_KEY = '你的服务密钥'
py -3.11 main.py --image data/photos/photo_desk1.jpg --command "拿起白色水杯" --output results/photo01.json --report results/photo01.md
```

仅接受 PNG/JPEG，最大 6 MB，模型请求超时默认 90 秒（可用 VLM_TIMEOUT 调整）。远程服务要求 HTTPS，本机可用 HTTP。图片与指令发送到用户配置的服务；程序不会将模型失败替换成预置识别结果。未配置模型也可完整运行离线分析。当前真实模型未实测，不能宣称已测得视觉准确率或推理性能。

## 修改场景和规则

examples/scene.json 是独立的人工标注模板。每个物体必须有唯一 id 和 category；可见颜色、材质可用于目标区分。contains_liquid、fragile、electrical、sharp 接受 true/false/null；fill_level 接受 empty/partial/full/unknown，未知项不能当成确定的否定值。bbox 可省略，它只是图像二维归一化范围，不是机器人坐标。

编辑 data/rules.json 可调整已有规则的描述与参数；改变规则触发逻辑需修改 safety/core.py。增加类别或同义词也在 core.py 修改 ALIASES。每次修改后运行测试和评估。具体案例与移植步骤见 docs/migration.md。

## 代码结构

```text
main.py                 命令行入口与 Markdown/HTML 报告生成
app.py                  本地 Web 图形工作台（单图 + 批量文件夹 + 人工澄清）
evaluate.py             离线回归与规则消融
evaluate_vlm.py         本机 Ollama 在线 10 样例批量与稳定性评测
start.bat / check.bat    Windows 示例运行和检查
safety/core.py          数据校验、任务解析、匹配与规则
safety/provider.py      两种视觉服务协议和模型输出校验
safety/preprocess.py    智能图片预处理（EXIF 矫正、缩放、压缩）
safety/visualize.py     结构化结果 → 自包含 HTML 可视化
safety/ledger.py        CRoSS 证据账本：输入快照冻结、三值风险与遮挡保守保留
safety/world_aci.py     结构化 3D 世界状态与具身 Agent 工具接口（含 CRoSS-Dual 规划）
sim/mujoco_cross_sim.py MuJoCo 3.8+ 双臂安全滤波与 CRoSS-Dual 20 次蒙特卡洛仿真
tools/generate_scene_images.py  生成合成场景示意图（一次性资产生成，需 Pillow）
tools/make_demo_video.py        生成演示视频 MP4（PIL 渲染 + ffmpeg 编码）
examples/scene.json     可直接编辑的场景模板
data/scenes.json        三组人工预置标注
data/rules.json         风险规则和参数来源
data/evaluation.json    15 条固定回归样例
data/experiment_template.csv  真实模型实验采集表模板
data/images/            合成场景示意图（演示/报告用，非真实照片）
data/photos/            5 张真实桌面照片 + 人工标注
tests/                  核心、命令行、可视化、模型、账本与 ACI 自动化测试
results/                实际生成的任务、可视化、演示视频与 MuJoCo 仿真结果（results/sim/）
docs/                   文档中心：项目综述、文件索引、后续完成、设计、实验、模型接入、演示、移植、周报与原始资料
```

## 可视化

加 `--html 路径` 会额外生成一个自包含 HTML：场景物体（包围框叠加在场景图上，含液体/易碎/电气/锐利徽标）、任务解析（动作/目标/目的地/方向）、安全约束（按严重程度着色、含依据与参数）、澄清与禁止项、建议步骤与使用限制。用浏览器直接打开该文件即可，无需服务。`--preset` 下若存在 `data/images/{预设}.png` 会自动叠加；`--scene-image` 或 `--image` 下叠加对应照片。

合成场景图由 `tools/generate_scene_images.py` 用 Pillow 一次性生成（运行时不需要 Pillow）；真实照片在 `data/photos/`。演示视频 `results/demo_video.mp4` 由 `tools/make_demo_video.py` 自动生成，详见 `docs/demo_video.md`；实验分析报告见 `docs/experiment_report.md`；模型接入见 `docs/model_service.md`。

## 测试与实验

双击 check.bat 或执行：

```powershell
py -3.11 -m unittest discover -s tests -v
py -3.11 evaluate.py
```

评估写入 results/offline_evaluation.csv、offline_summary.json 和 offline_report.md。当前 15 条固定样例覆盖正常任务、目标不符、歧义、液体未知、危险放置、锐利物体、电气触碰与不支持的指令。启用规则应全部满足预期；关闭规则是有意的消融对照。开发回归集的通过率不能写成视觉识别准确率，也不能把关闭规则等同于 VLM-only 基线。

## 输出含义与边界

ready_for_review 表示字段完整且等待后续规划与审核；needs_clarification 表示目标不明、属性未知或指令不完整；blocked 表示触发已定义的禁止项。executable 恒为 false，task_plan 只提供建议步骤，不执行机器人动作。

含液体容器会生成竖直、限速与限加速度约束；非目标物体作为障碍；潜在液体不得穿越电子设备上方。夹持力没有实机标定时输出定性要求和 null，数值约束都是教学初值。图像左右采用观察者视角。程序不提供三维定位、手眼标定、抓取位姿、运动学、轨迹碰撞检测或实际控制，无法保证放置区域可达或整条轨迹物理安全。

本地解析器支持常用中文单步模板，不承诺任意自然语言；复杂表达可由模型辅助提取，但仍需审核。模型可见性和语义判断也会出错，未知信息应保留未知。

## 常见问题

- 找不到 Python：确认安装 Python 3.11+；若 py 启动器不可用，用 python 替换命令中的 py -3.11。
- 文件不存在：先切换到项目目录，或使用加引号的绝对路径。
- JSON 无法解析：使用 UTF-8，检查双引号、逗号与 true/false/null；人工输入格式以 examples/scene.json 为准。
- 无匹配目标：检查指令类别、颜色和材质是否都符合标注；系统不会为了匹配而忽略颜色。
- 模型连接失败：核对服务已启动、完整 URL、协议、模型名与密钥。上游错误不写入结果文件。
- 任务被阻止或要求澄清：查看 clarifications 与 blocked_reasons，修改指令或修正证据后重新运行；这不是程序崩溃。
