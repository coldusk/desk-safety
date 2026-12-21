# 项目综述

> **文档定位**：本文档是项目的**总览与入口说明书**，承载项目背景、目标、研究内容、系统架构、成果清单、能力边界与快速开始。读完这一篇，即可对项目有完整认识。
> **不承载**：接口字段细节（见 design.md）、实验数据（见 experiment_report.md）、模型接入步骤（见 model_service.md）、后续排期（见 next_steps.md）。
> **读者**：课程小组成员、指导教师、答辩评委、后续接手者。
> **建议阅读顺序**：本篇 → file_index.md（文件索引）→ next_steps.md（后续完成）。

---

## 0 一页速览

| 项 | 内容 |
|---|---|
| 项目名称 | 基于视觉语言模型与规则库的机械臂桌面操作任务解析及安全约束生成 |
| 一句话 | 输入一张桌面照片 + 一条中文指令，输出结构化任务（动作/目标/目的地/方向）与可追溯的安全约束。 |
| 核心思想 | **模型只提取事实，安全由可审计的规则库决定**，不依赖黑箱输出。 |
| 技术栈 | Python 3.11，运行时仅标准库；可选接入 Ollama / OpenAI 兼容 VLM。 |
| 关键数字 | 7 条安全规则、3 个预置场景、15 条回归样例、3 张真实照片、35 项测试、31 秒演示视频。 |
| 交付形态 | 命令行程序 + 测试集 + 实验分析报告 + 演示视频 + HTML 可视化。 |
| 能力边界 | 输出「待审核任务规范」（`executable=false`），不执行机器人动作。 |

## 1 项目背景与选题

本课题属于「专业工程训练」课程，源自团队「极限安全具身智能体」项目中**感知—决策链路的前半段**：把桌面场景与人类指令转成机器人可理解、安全可审计的任务规范。

选择这一子课题的原因：

1. **安全是具身智能的准入门槛**：高风险场景不能只靠黑箱模型保证安全，需要可解释、可验证、可配置的安全边界；
2. **大模型适合理解、不适合担保**：VLM 擅长识别物体与理解指令，但不适合直接产出安全阈值；
3. **规则库可审计、可修改**：把安全知识沉淀为显式规则，才能对齐功能安全与协作机器人标准。

原始资料见 [`source/`](source/)（《极限安全具身智能体.md》与选题 docx 的副本），整合过程见 [`migration.md`](migration.md)。

## 2 研究目标与内容

对应题目要求，系统完成四件事：

| 研究内容 | 具体任务 | 落点 |
|---|---|---|
| ① 桌面物体及风险属性识别 | 识别类别、颜色、材质，以及含液体、易碎、电气、锐利等风险属性 | `safety/core.py`、`safety/provider.py` |
| ② 自然语言任务解析与目标匹配 | 解析动作/目标/目的地/方向；同义词归一化后按类别+颜色+材质精确匹配 | `parse_task`、`match_object` |
| ③ 任务相关安全规则检索 | 依据目标与环境属性匹配抓取/交互规则，生成约束 | `data/rules.json`、`analyze` |
| ④ 结构化结果可视化展示 | JSON / Markdown / 自包含 HTML 三类输出 | `main.py`、`safety/visualize.py` |

典型任务覆盖：含液体物体搬运、易碎物体操作、电子设备附近/上方放置、目标歧义、属性未知、电气触碰、锐利物体。

## 3 系统架构

### 3.1 数据流

```
桌面图像 + 自然语言指令
        │
        ▼
[视觉语言模型] 提取物体属性与任务字段（在线）  或  [人工标注 JSON]（离线）
        │
        ▼
[场景协议校验] 类别归一化、布尔属性、装填状态一致性、bbox 合法性
        │
        ▼
[任务解析与目标匹配] 动作/目标/目的地/方向 + 类别颜色材质精确筛选
        │
        ▼
[规则库检索] 7 条规则 → 约束列表（含 severity / hard / parameters / evidence）
        │
        ▼
[状态判定] blocked / needs_clarification / ready_for_review
        │
        ▼
[JSON + Markdown + HTML] 结构化输出（executable=false）
```

### 3.2 模块

| 模块 | 文件 | 职责 |
|---|---|---|
| 命令行入口 | `main.py` | 参数解析、输入选择、三类输出 |
| 核心逻辑 | `safety/core.py` | 校验、解析、匹配、规则触发、状态判定 |
| 视觉服务适配 | `safety/provider.py` | 两种协议、提示词、输出校验、错误处理 |
| 可视化 | `safety/visualize.py` | 结构化结果 → 自包含 HTML |
| 离线评估 | `evaluate.py` | 固定样例回归、规则消融 |
| 规则与数据 | `data/*.json` | 规则库、场景、样例、采集模板 |
| 场景图/视频工具 | `tools/` | 合成示意图、演示视频（开发期工具） |

### 3.3 关键设计决策

1. **模型与规则分离**：模型只输出 `{scene, task}` 事实，安全参数全部来自 `rules.json`；模型无法绕过禁止项。
2. **歧义必须澄清**：多候选或零候选一律 `needs_clarification`，绝不因颜色不符而回退猜测。
3. **未知保守处理**：液体状态未知按「潜在含液体」加竖直约束；属性未知保留 `null` 而非臆测。
4. **禁止项优先**：状态判定顺序为 `blocked` > `needs_clarification` > `ready_for_review`。
5. **可追溯**：每条约束带 `rule_id`、`severity`、`hard`、`parameters`、`evidence`、`parameter_source`。

## 4 数据与测试集

| 数据 | 文件 | 内容 |
|---|---|---|
| 预置场景 | `data/scenes.json` | `desk`（水杯/笔记本/纸盒）、`ambiguity`（双杯）、`uncertainty`（水瓶/插线板/刀具） |
| 规则库 | `data/rules.json` | 7 条规则与参数来源 |
| 回归样例 | `data/evaluation.json` | 15 条，覆盖 12 类情况 |
| 真实照片 | `data/photos/` | 3 张 CC0/CC BY 照片 + 人工标注 + 许可说明 |
| 合成示意图 | `data/images/` | 3 张示意图（与 bbox 对齐） |
| 采集模板 | `data/experiment_template.csv` | 真实模型实验 19 字段模板 |

## 5 已实现成果

| 成果 | 位置 | 状态 |
|---|---|---|
| 可运行程序 | `main.py` + `safety/` | ✅ 标准库零依赖 |
| 自动化测试 | `tests/` | ✅ 35 项通过 |
| 离线回归与消融 | `results/offline_*.{csv,json,md}` | ✅ 状态正确率 73.3%→100%，关键规则漏检率 100%→0% |
| 任务产物 | `results/*.json`、`*.md` | ✅ 预置场景 + 真实照片 |
| HTML 可视化 | `results/*.html` | ✅ 含照片叠加与包围框 |
| 演示视频 | `results/demo_video.mp4` | ✅ 31 秒、1280×720、脚本生成 |
| 实验分析报告 | `docs/experiment_report.md` | ✅ 离线数据已填，在线待实测 |
| 文档体系 | `docs/` | ✅ 见 file_index.md |

## 6 能力边界

**能做**：单张静态图像的物体属性校验；单步中文指令解析；精确目标匹配与歧义澄清；规则化安全约束生成；三类结构化输出与可视化。

**不能做**：任意自然语言泛化；三维定位、手眼标定、抓取位姿、运动学、轨迹碰撞检测；实机控制与物理安全保证；真实模型识别精度（尚未接入实测）。

> 所有数值（10°、0.05 m/s、0.1 m/s² 等）均为教学初值，**不构成实机安全认证**。

## 7 目录速览

```text
desk-safety/
├─ README.md                入口：快速开始 + 导航
├─ main.py / evaluate.py    程序入口 / 离线评估
├─ safety/                  核心逻辑、模型适配、可视化
├─ data/                    规则、场景、样例、照片、采集模板
├─ results/                 实际产物（JSON/MD/HTML/CSV/MP4）
├─ tests/                   35 项测试
├─ tools/                   示意图与视频生成脚本
└─ docs/                    文档中心（见 file_index.md）
```

## 8 快速开始

```powershell
cd desk-safety

# 1) 预置场景 + 可视化
py -3.11 main.py --preset desk --command "把白色陶瓷水杯放到电脑左边" --html results/demo_task.html

# 2) 真实照片 + 人工标注 + 可视化
py -3.11 main.py --scene data/photos/scene_desk1.json --scene-image data/photos/photo_desk1.jpg --command "把水杯放到电脑左边" --html results/photo_desk1.html

# 3) 回归
py -3.11 -m unittest discover -s tests -v
py -3.11 evaluate.py
```

## 9 文档导航

**三大优先文档**：

| 文档 | 解决的问题 |
|---|---|
| [project_overview.md](project_overview.md)（本篇） | 项目是什么、做到什么程度 |
| [file_index.md](file_index.md) | 每个文件是干什么的 |
| [next_steps.md](next_steps.md) | 还差什么、下一步怎么做 |

支撑文档：见 [docs/README.md](README.md) 的完整对照表。

## 10 术语表

| 术语 | 含义 |
|---|---|
| `action` | 动作类型：`pick` 抓取 / `place` 放置 / `touch` 触碰 / `unknown` |
| `target_id` / `destination_id` | 目标物体 / 目的地物体的场景内唯一 ID |
| `direction` | 相对目的地的方向：left/right/above/below/front/behind/near |
| `status` | `ready_for_review` 待审核 / `needs_clarification` 需澄清 / `blocked` 被阻止 |
| `rule_id` | 规则标识，如 `LIQUID_UPRIGHT`、`LIQUID_ELECTRICAL` |
| `hard` | 硬约束，后续规划必须考虑 |
| `executable` | 恒为 `false`，表示不执行机器人动作 |
| `bbox` | 归一化图像包围框 `[x1,y1,x2,y2]`，**不是**机器人坐标 |
| VLM | 视觉语言模型（Vision-Language Model） |
