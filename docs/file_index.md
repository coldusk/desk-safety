# 文件索引

> **文档定位**：本文档是**全项目文件地图**，逐一说明每个文件/目录是什么、干什么用、什么时候需要改。找文件、判断「该改哪」时先看这里。
> **不承载**：系统设计细节（见 design.md）、实验数据（见 experiment_report.md）、后续排期（见 next_steps.md）。
> **读者**：所有接触本项目的人。
> **维护规则**：新增/删除文件时同步更新本表；`results/` 为生成物，随代码重新生成。

---

## 0 一分钟看懂

| 我想… | 去这里 |
|---|---|
| 刚接手这个项目 | `docs/handover.md`（承接说明） |
| 跑起来 | `main.py`、`check.bat` |
| 改安全规则 | `data/rules.json` + `safety/core.py` |
| 改场景/物体标注 | `data/scenes.json`、`examples/scene.json`、`data/photos/scene_*.json` |
| 接视觉模型 | `safety/provider.py` + `docs/model_service.md` |
| 改输出格式/可视化 | `main.py`、`safety/visualize.py` |
| 加测试 | `tests/` |
| 重新生成演示素材 | `tools/` |
| 看文档 | `docs/`（入口 `docs/README.md`） |

---

## 1 根目录

| 文件 | 类型 | 作用 | 何时改 |
|---|---|---|---|
| `README.md` | 文档 | 项目入口：快速开始、命令、结构、文档导航 | 入口信息变化时 |
| `main.py` | 程序 | 命令行入口：`--preset/--scene/--image/--scene-image`、`--output/--report/--html` | 增删参数、改输出流程 |
| `evaluate.py` | 程序 | 离线回归 + 规则消融，写 `results/offline_*` | 改评估口径 |
| `start.bat` | 脚本 | Windows 双击跑默认示例 | 默认示例变化时 |
| `check.bat` | 脚本 | Windows 双击跑单元测试 + 离线评估 | 检查流程变化时 |
| `.gitignore` | 配置 | 忽略 `__pycache__`、`.env`、日志等 | 新增忽略项时 |

## 2 `safety/`（核心包）

| 文件 | 作用 | 何时改 |
|---|---|---|
| `__init__.py` | 包声明 | 一般不动 |
| `core.py` | 数据校验、任务解析、目标匹配、规则触发、状态判定 | 改解析/匹配/规则逻辑、加类别同义词 |
| `provider.py` | 两种 VLM 协议、内置提示词、模型输出校验、错误处理 | 改模型协议或提示词 |
| `visualize.py` | 结构化结果 → 自包含 HTML | 改可视化布局/字段 |

## 3 `data/`（数据与规则）

| 文件 | 作用 | 何时改 |
|---|---|---|
| `rules.json` | 7 条安全规则 + 参数来源 | 调规则参数/描述 |
| `scenes.json` | 3 个预置场景（desk/ambiguity/uncertainty） | 加预置场景 |
| `evaluation.json` | 15 条回归样例（期望任务/状态/必需规则） | 加回归样例 |
| `experiment_template.csv` | 真实模型实验采集表模板（19 字段，含 3 条示例） | 改采集字段 |
| `images/` | 3 张合成示意图（`desk/ambiguity/uncertainty.png`）+ 说明 | 由 `tools/generate_scene_images.py` 生成 |
| `photos/` | 3 张真实照片 + 3 份人工标注 + 许可说明 | 见其内部 `README.md` |

`data/photos/` 明细：

| 文件 | 作用 |
|---|---|
| `photo_desk1.jpg` | 俯拍：笔记本 + 马克杯（含液体）+ 绿植（CC BY 2.0） |
| `photo_desk2.jpg` | 俯拍木桌：笔记本 + 咖啡杯 + 手机 + 盆栽 + 笔记本（CC0） |
| `photo_desk3.jpg` | 斜拍：纸杯（含液体）+ 笔记本 + 绿植（CC0） |
| `scene_desk1/2/3.json` | 对应照片的人工标注（bbox + 风险属性） |
| `README.md` | 照片来源、许可、标注说明、运行命令 |

## 4 `tests/`（自动化测试，35 项）

| 文件 | 覆盖 |
|---|---|
| `test_core.py` | 场景校验、任务解析、目标匹配、规则触发、状态判定 |
| `test_cli.py` | 命令行入口、文件输入输出、`--html`、`--scene-image`、错误路径 |
| `test_provider.py` | 两种协议模拟、网络错误、图片校验 |
| `test_visualize.py` | HTML 结构、转义、图片嵌入、落盘 |

## 5 `tools/`（开发期工具，运行时不依赖）

| 文件 | 作用 | 依赖 |
|---|---|---|
| `generate_scene_images.py` | 生成 3 张合成场景图到 `data/images/` | Pillow |
| `make_demo_video.py` | 渲染 6 个镜头并编码为 `results/demo_video.mp4` | Pillow + ffmpeg |

> 这两个工具只在生成素材时使用；主程序与测试**不需要** Pillow 或 ffmpeg。

## 6 `results/`（生成物，可重建）

| 文件 | 来源 | 说明 |
|---|---|---|
| `demo_task.{json,md,html}` | `main.py --preset desk` | 正常任务示例 |
| `blocked.{json,md,html}` | `main.py --preset desk`（放到上方） | 被阻止示例 |
| `ambiguity.html` | `main.py --preset ambiguity` | 歧义澄清示例 |
| `uncertainty_liquid/sharp/touch.html` | `main.py --preset uncertainty` | 未知/锐利/电气示例 |
| `photo_desk1.html` | `--scene` + `--scene-image` | 真实照片叠加示例 |
| `photo_desk2_blocked.html` | 同上（放到上方） | 照片 + 被阻止 |
| `photo_desk3.html` | 同上（抓取） | 照片 + 抓取 |
| `offline_evaluation.csv` | `evaluate.py` | 逐样例结果 |
| `offline_summary.json` | `evaluate.py` | 汇总指标 |
| `offline_report.md` | `evaluate.py` | 可读报告 |
| `demo_video.mp4` | `tools/make_demo_video.py` | 演示视频 |
| `manual.json`、`example_task.json` | 早期示例 | 历史产物 |

> `results/` 内的文件由程序生成，**不要手工编辑**；需要更新时重跑对应命令。

## 7 `docs/`（文档中心）

| 文件 | 承载内容 | 读者 |
|---|---|---|
| `handover.md` | **承接说明**：第一天跑通、任务导向修改表、常见坑、交接检查表 | 接手人（首读） |
| `project_overview.md` | **项目综述**：背景、目标、架构、成果、边界、快速开始 | 所有人 |
| `file_index.md` | **文件索引**：本文件 | 所有人（查文件） |
| `next_steps.md` | **后续完成**：现状、路线图、实验采集、分工、风险 | 小组/教师 |
| `README.md` | 文档导航与阅读路径 | 所有人 |
| `design.md` | 系统设计与接口：数据流、场景/任务协议、约束表、退出码 | 开发者 |
| `experiment.md` | 实验设计与计分口径（离线/在线） | 实验负责人 |
| `experiment_report.md` | 实验分析报告（含实际离线数据） | 报告/答辩 |
| `model_service.md` | 模型服务提供说明：契约、三种方式、排错、验收 | 接模型的人 |
| `demo_video.md` | 演示视频说明与手动分镜 | 答辩 |
| `migration.md` | 与原项目对照、移植与扩展步骤 | 接手者 |
| `course_report.md` | 课程报告框架（待填姓名/分工/结果） | 写报告的人 |
| `verification.md` | 交付验证记录（测试/评估/产物） | 验收 |
| `plans/2026-10-25-project.md` | 历史实施计划存档 | 追溯用 |
| `source/极限安全具身智能体.md` | 项目原始资料副本（1832 行） | 追溯用 |
| `source/机器人方向选题-2026-10-18.docx` | 选题要求 docx 副本 | 追溯用 |

## 8 其他

| 文件 | 作用 |
|---|---|
| `examples/scene.json` | 可直接编辑的人工标注模板（`--scene` 的输入格式） |
| `__pycache__/` | Python 字节码缓存，可删，已被 `.gitignore` 忽略 |

---

## 9 修改指引（按目标）

| 目标 | 需要改 | 需要跑 |
|---|---|---|
| 调整某条规则的参数 | `data/rules.json` | 测试 + `evaluate.py` |
| 新增一条规则 | `data/rules.json` + `safety/core.py` | 测试 |
| 加类别或同义词 | `safety/core.py` 的 `ALIASES` | 测试 |
| 加预置场景 | `data/scenes.json` | 测试 |
| 加回归样例 | `data/evaluation.json` | `evaluate.py` |
| 换真实照片 | `data/photos/` + 标注 JSON | `main.py --scene ... --scene-image ...` |
| 改模型协议/提示词 | `safety/provider.py` | `tests/test_provider.py` |
| 改可视化 | `safety/visualize.py` | `tests/test_visualize.py` |
| 重生成示意图 | `tools/generate_scene_images.py` | 用带 Pillow 的 Python |
| 重生成视频 | `tools/make_demo_video.py` | 用带 Pillow 的 Python + ffmpeg |

## 10 命名与放置约定

- 代码/数据/文档文件名使用**英文小写 + 下划线**，内容用中文；
- 文档放在 `docs/`，一对一主题，不建子目录（`source/`、`plans/` 为归档例外）；
- 生成物只放 `results/`，源数据只放 `data/`，脚本只放 `tools/`；
- 每个 `.md` 文档开头必须有「文档定位」块（承载什么、不承载什么、读者）。
