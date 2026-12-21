# 文档中心

> **文档定位**：本文档是**全项目文档的导航中枢**，说明有哪些文档、每篇承载什么、不同角色该按什么顺序读。找文档先看这里。
> **不承载**：项目内容本身（见 project_overview.md）、文件级说明（见 file_index.md）、后续排期（见 next_steps.md）。
> **读者**：所有接触本项目的人。

---

## 0 先读这四篇

| 顺序 | 文档 | 解决什么问题 |
|---|---|---|
| 1 | [handover.md](handover.md) | 接手后第一天做什么、每件事改哪个文件 |
| 2 | [project_overview.md](project_overview.md) | 项目是什么、做到什么程度、怎么跑 |
| 3 | [file_index.md](file_index.md) | 每个文件/目录是干什么的 |
| 4 | [next_steps.md](next_steps.md) | 还差什么、下一步怎么做、做到什么算完成 |

## 1 按角色选阅读路径

### 评委 / 教师（10 分钟）

`project_overview.md` → `experiment_report.md` 第 5 节（结果）→ `results/demo_video.mp4` → `verification.md`

### 新组员 / 接手者（半天）

`handover.md`（接手必读）→ `README.md`（跑通）→ `design.md`（协议与规则）→ `migration.md`（怎么改）→ `next_steps.md`（当前进度）

### 要接模型的人（1 小时）

`model_service.md`（契约与三种提供方式）→ 配好环境变量 → `main.py --image` 冒烟测试

### 要写报告 / 做答辩的人

`course_report.md`（框架）→ `experiment_report.md`（数据）→ `demo_video.md`（视频）→ `next_steps.md` 第 4 节（采集规范）

## 2 全部文档对照表

| 文档 | 承载内容 | 不承载 | 读者 |
|---|---|---|---|
| [handover.md](handover.md) | 交接：第一天跑通、任务导向修改表、交接检查表、不要动清单 | 设计原理、实验数据 | 接手人 |
| [project_overview.md](project_overview.md) | 项目综述：背景、目标、架构、成果、边界、快速开始、术语 | 字段细节、实验数据、排期 | 所有人 |
| [file_index.md](file_index.md) | 全项目文件地图与修改指引 | 设计细节、实验数据 | 所有人 |
| [next_steps.md](next_steps.md) | 现状盘点、阶段路线图、实验采集规范、分工、风险、提交清单 | 具体代码实现 | 小组/教师 |
| [design.md](design.md) | 数据流、场景/任务协议、约束表、退出码、Python 接口 | 实验数据、排期 | 开发者 |
| [experiment.md](experiment.md) | 实验设计、指标定义、消融口径、真实模型实验要求 | 具体结果数字 | 实验负责人 |
| [experiment_report.md](experiment_report.md) | 实验分析报告：设置、结果、逐样例行为、失效分析 | 排期、分工 | 报告/答辩 |
| [model_service.md](model_service.md) | 模型服务契约、两种协议、三种提供方式、排错、验收清单 | 规则逻辑、实验数据 | 接模型的人 |
| [demo_video.md](demo_video.md) | 已生成视频说明、手动复现命令、真人录制分镜 | 实验指标 | 答辩 |
| [migration.md](migration.md) | 与原项目对照、场景/规则/模型移植步骤、后续接机械臂 | 当前进度 | 接手者 |
| [course_report.md](course_report.md) | 课程报告章节框架与待填项 | 实验数据（引用报告） | 写报告的人 |
| [verification.md](verification.md) | 交付验证记录：测试、评估、产物清单、未验证项 | 设计说明 | 验收 |
| [plans/2026-10-25-project.md](plans/2026-10-25-project.md) | 历史实施计划存档（只读） | — | 追溯 |
| [source/](source/) | 选题 docx 与项目原文副本（只读） | — | 追溯 |

## 3 目录结构

```text
desk-safety/
├─ README.md                项目入口（快速开始 + 导航）
├─ main.py                  命令行入口
├─ evaluate.py              离线评估
├─ safety/                  核心包（core / provider / visualize）
├─ data/                    规则、场景、样例、照片、采集模板
├─ results/                 生成物（JSON/MD/HTML/CSV/MP4）
├─ tests/                   35 项测试
├─ tools/                   示意图与视频生成
└─ docs/                    本目录
   ├─ handover.md           ★ 承接说明（交接必读）
   ├─ project_overview.md   ★ 项目综述
   ├─ file_index.md         ★ 文件索引
   ├─ next_steps.md         ★ 后续完成
   ├─ README.md             （本文件）文档导航
   ├─ design.md
   ├─ experiment.md
   ├─ experiment_report.md
   ├─ model_service.md
   ├─ demo_video.md
   ├─ migration.md
   ├─ course_report.md
   ├─ verification.md
   ├─ plans/                历史计划
   └─ source/               原始资料副本
```

## 4 文档管理约定

1. **每篇必须有「文档定位」块**：写明承载什么、不承载什么、读者是谁、相关文档。
2. **一篇一主题**：不复述其他文档内容，需要时用链接引用。
3. **数字以 `results/` 为准**：文档中的指标若与 `results/` 不一致，以实际生成结果为准并回填文档。
4. **区分「已实现」与「待实测」**：未接入模型前，不得把离线回归写成视觉精度。
5. **更新时机**：代码行为变化 → 同步 `design.md`；新增样例 → 同步 `experiment_report.md`；完成阶段 → 更新 `next_steps.md` 的现状表。
6. **命名**：英文小写 + 下划线；中文内容；`source/`、`plans/` 只读归档。

## 5 文档状态一览

| 文档 | 状态 | 待办 |
|---|---|---|
| handover.md | ✅ 完成 | 交接时填写第 10 节 |
| project_overview.md | ✅ 完成 | 阶段推进后更新成果表 |
| file_index.md | ✅ 完成 | 增删文件时同步 |
| next_steps.md | ✅ 完成 | 阶段完成后更新现状 |
| design.md | ✅ 完成 | 接口变化时同步 |
| experiment.md | ✅ 完成 | — |
| experiment_report.md | 🟡 离线已填 | 在线实验数据待补 |
| model_service.md | ✅ 完成 | 模型实测后补耗时样例 |
| demo_video.md | ✅ 完成 | 换视频后更新说明 |
| migration.md | ✅ 完成 | — |
| course_report.md | 🟡 框架 | 填姓名、分工、真实结果 |
| verification.md | ✅ 完成 | 每次交付前更新 |
