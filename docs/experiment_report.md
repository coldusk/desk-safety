# 实验分析报告

> **文档定位**：本文档承载**实验分析报告**——实验设置、离线回归与消融结果、逐样例行为、失效边界、真实模型实验方案，是课程报告与答辩的核心证据。
> **不承载**：实验设计口径的完整定义（见 experiment.md）、后续排期（见 next_steps.md）。
> **读者**：指导教师、答辩评委、报告撰写者。
> **说明**：离线部分数据可直接复现；在线部分标注「待实测」，接入模型后按本报告口径填写。

## 基于视觉语言模型与规则库的机械臂桌面操作任务解析及安全约束生成

> 本报告对已实现系统进行实验说明与结果分析。离线部分数据可直接复现；真实视觉模型部分标注了「待实测」，接入模型后按本报告口径填写即可，不预先虚构结果。

---

## 1 研究问题与目标

面向机械臂桌面物品整理场景，系统接收一张桌面场景图像与一条自然语言操作指令（如「把白色陶瓷水杯放到电脑左边」），需要完成四件事：

1. **物体及风险属性识别**：识别场景中的物体类别、颜色、材质，以及含液体、易碎、电气、锐利等风险属性；
2. **自然语言任务解析与目标匹配**：解析操作类型（抓取/放置/触碰）、目标物体、目的地与空间方向，并在场景物体中做同义词归一化后的精确匹配；
3. **任务相关安全规则检索**：依据目标与环境的属性，匹配抓取与环境交互规则，生成结构化安全约束；
4. **结构化结果的可视化展示**：把任务、约束与澄清/禁止项以可读形式呈现，为机械臂后续运动规划提供输入。

核心设计原则是**模型只提取事实、规则只由可审计的规则库决定**，从而保证安全结论可追溯、可修改，不依赖黑箱输出。

## 2 系统总体设计

数据流程：

```
桌面图像 + 自然语言指令
        │
        ▼
[视觉语言模型] 提取物体属性与任务字段（在线）  或  [人工标注 JSON]（离线）
        │
        ▼
[场景协议校验] 类别归一化、布尔属性类型、装填状态一致性
        │
        ▼
[任务解析与目标匹配] 动作/目标/目的地/方向 + 类别颜色材质精确筛选
        │
        ▼
[规则库检索] 依据目标与环境属性匹配安全规则，生成约束列表
        │
        ▼
[状态判定] blocked / needs_clarification / ready_for_review
        │
        ▼
[JSON + Markdown 报告 + HTML 可视化] 结构化输出
```

模块划分：

| 模块 | 文件 | 职责 |
|---|---|---|
| 命令行入口 | `main.py` | 参数解析、输入选择、JSON/Markdown/HTML 输出 |
| 核心逻辑 | `safety/core.py` | 场景校验、任务解析、目标匹配、规则触发 |
| 视觉服务适配 | `safety/provider.py` | Ollama 与 Chat Completions 两种协议、模型输出校验 |
| 可视化 | `safety/visualize.py` | 结构化结果 → 自包含 HTML |
| 离线评估 | `evaluate.py` | 固定样例回归与规则消融 |
| 规则与数据 | `data/*.json` | 规则库、预置场景、评估样例 |
| 场景图像 | `data/images/*.png` | 合成示意图（演示用，非真实照片） |
| 真实照片 | `data/photos/*.jpg` | Wikimedia Commons 自由许可照片 + 人工标注 |

系统边界：输出「待审核任务规范」，`executable` 恒为 `false`，不下发任何机器人动作；不含深度定位、手眼标定、抓取位姿、运动学与轨迹碰撞检测。

## 3 数据协议与典型场景

### 3.1 场景协议

每个物体至少包含唯一 `id` 与 `category`；`color`、`material` 支持同义词归一化；`contains_liquid / fragile / electrical / sharp` 只接受 `true / false / null`（未知为 `null`）；`fill_level` 为 `empty / partial / full / unknown`；`bbox` 为归一化图像包围框（可选）。一致性校验拒绝「含液体却标 empty」等冲突标注，未知项不会被臆测为确定值。

### 3.2 典型场景测试集

预置 3 组场景、15 条评估样例（`data/scenes.json`、`data/evaluation.json`）：

| 场景 | 物体 | 覆盖的典型任务 |
|---|---|---|
| `desk` | 白色陶瓷水杯（含液体、易碎）、银色笔记本（电气）、红色空纸盒 | 含液体搬运、易碎操作、电子设备附近/上方放置 |
| `ambiguity` | 白色空杯、蓝色含液杯、棕色纸盒 | 同类多物体目标歧义、颜色区分 |
| `uncertainty` | 绿色水瓶（液体未知）、插线板（电气）、刀具（锐利） | 液体状态未知、电气触碰、锐利物体 |

15 条样例覆盖：正常放置、含液体放电子设备上方（应阻止）、空纸盒抓取、颜色不符、目的地缺失、目标歧义、液体未知、电气触碰（应阻止）、锐利物体、否定指令、多步骤指令、不支持动作、方向缺失等 12 类情况。

### 3.3 真实照片测试集

除合成场景外，另提供 3 张自由许可的真实桌面照片（`data/photos/`）及人工标注（`scene_desk*.json`），用于验证真实图像上的标注协议、目标匹配与可视化叠加：

| 文件 | 内容 | 许可 | 典型任务 | 结果 |
|---|---|---|---|---|
| `photo_desk1.jpg` | 俯拍白色桌面：银色笔记本 + 白色陶瓷马克杯（含液体）+ 绿植 | CC BY 2.0（署名） | 把水杯放到电脑左边 / 电脑上方 | 正常 / 被阻止 |
| `photo_desk2.jpg` | 俯拍木桌：银色笔记本 + 白色咖啡杯 + 黑色手机 + 盆栽 + 笔记本 | CC0 | 把咖啡杯放到电脑上方 | 被阻止 |
| `photo_desk3.jpg` | 斜拍白色桌面：纸杯（含液体）+ 白色笔记本 + 白盆绿植 | CC0 | 拿起水杯 | 正常 |

标注采用先看图、后标框的方式，包围框已人工核对与照片物体对齐；`--scene-image` 参数可把照片叠加进 HTML 可视化。真实照片的自动识别（视觉模型）见 `docs/model_service.md`，接入后按 `docs/experiment.md` 采集指标。

## 4 任务解析与安全规则

### 4.1 任务解析

本地解析器支持常用中文单步模板：`放到/移到/拿到` 等触发放置动作并切分目标与目的地，`拿起/抓取` 触发抓取，`触碰/接触` 触发触碰。否定（不要/别/禁止）、多步骤（然后/接着/同时/和）等表达一律判定为 `unknown` 并要求改写为单一肯定操作。

目标匹配要求类别、显式颜色、显式材质**全部相符**；存在多个候选或零候选时输出澄清，**绝不因颜色不符而回退猜测**。模型在线提取时，保留用户原始修饰词，防止模型省略颜色后误选目标。

### 4.2 规则库（`data/rules.json`）

| rule_id | 类型 | 触发依据 | 关键参数（教学初值） |
|---|---|---|---|
| WORKSPACE | 前置条件 | 已匹配目标 | 需标定、需急停 |
| LIQUID_UPRIGHT | 姿态/运动 | 明确含液体或容器液体未知 | 倾角≤10°、速度≤0.05 m/s、加速度≤0.1 m/s² |
| FRAGILE_GENTLE | 抓取 | 易碎属性或玻璃/陶瓷材质 | 轻柔夹持，夹持力需实机标定 |
| AVOID_CONTACT | 空间 | 非目标物体 | 最小间距 0.1 m，禁止主动接触 |
| LIQUID_ELECTRICAL | 空间 | 潜在液体目标 × 电气障碍物 | 禁止穿越上方，间距 0.15 m；目的地为设备上方时阻止 |
| SHARP_REVIEW | 前置条件 | 锐利目标或刀具 | 需人工确认抓取区域与防护 |
| ELECTRICAL_TOUCH | 禁止 | 电气目标的触碰指令 | 未定义规程时拒绝 |

状态判定：存在禁止项 → `blocked`；否则存在澄清项 → `needs_clarification`；否则 → `ready_for_review`。禁止项优先于澄清。

## 5 实验结果

### 5.1 环境

Windows 10/11、Python 3.11.5，运行时代码仅用标准库（无 pip 依赖）。测试执行 `python -m unittest discover -s tests -v` 与 `python evaluate.py`，结果写入 `results/`。

### 5.2 单元测试

39 项测试全部通过，覆盖：核心规则、扩展桌面类别与电气设备（键盘/显示器/绿植）、场景校验（冲突/重复 ID/非法 bbox）、任务解析与同义词、目标匹配与失败原因、禁止项、命令行子进程入口、文件输入输出、HTML 可视化（含目标/目的地高亮与物体详情表）、图片格式校验、两种模型协议模拟、像素 bbox 归一化、类型纠正、重试机制与网络错误处理。

### 5.3 离线回归与规则消融

15 条固定样例，分别以「启用规则」和「关闭规则」运行，结果如下（数据源：`results/offline_evaluation.csv`）：

| 配置 | 样例数 | 任务字段正确率 | 状态正确率 | 关键规则漏检率 | 平均耗时 |
|---|---:|---:|---:|---:|---:|
| 关闭规则 | 15 | 100.0% | 73.3% | 100.0% | 0.39 ms |
| 启用规则 | 15 | 100.0% | 100.0% | 0.0% | 0.29 ms |

说明：

- **任务字段正确率**（action / target_id / destination_id / direction 四项全对）恒为 100%，说明解析与匹配层不受规则开关影响；
- **状态正确率**在启用规则后由 73.3% 提升到 100%：关闭规则时，「含液体放设备上方」「电气触碰」「液体未知」「锐利物体」4 条风险样例无法被阻止或澄清；
- **关键规则漏检率**由 100% 降至 0%，16 个必需规则实例全部命中。

这一消融说明规则库层对已覆盖风险的有效性，但**只反映固定开发样例上的回归，不等于对真实图片或任意指令的泛化能力**。

### 5.4 逐样例行为（启用规则）

| case_id | 指令 | 期望状态 | 实际状态 | 触发关键规则 |
|---|---|---|---|---|
| normal_place | 把白色陶瓷水杯放到电脑左边 | ready_for_review | ready_for_review | LIQUID_UPRIGHT、FRAGILE_GENTLE、LIQUID_ELECTRICAL |
| unsafe_above | 把水杯放到电脑上方 | blocked | blocked | LIQUID_UPRIGHT、LIQUID_ELECTRICAL |
| empty_box | 拿起红色纸盒 | ready_for_review | ready_for_review | WORKSPACE、AVOID_CONTACT |
| wrong_color | 拿起蓝色水杯 | needs_clarification | needs_clarification | —（无匹配） |
| missing_destination | 放下水杯 | needs_clarification | needs_clarification | LIQUID_UPRIGHT |
| ambiguous_cup | 拿起水杯 | needs_clarification | needs_clarification | —（多候选） |
| blue_cup | 拿起蓝色水杯 | ready_for_review | ready_for_review | LIQUID_UPRIGHT |
| empty_cup_place | 把白色水杯放到纸盒右边 | ready_for_review | ready_for_review | FRAGILE_GENTLE、AVOID_CONTACT |
| unknown_liquid | 拿起水瓶 | needs_clarification | needs_clarification | LIQUID_UPRIGHT、LIQUID_ELECTRICAL |
| electrical_touch | 触碰插线板 | blocked | blocked | ELECTRICAL_TOUCH |
| sharp_pick | 拿起刀具 | needs_clarification | needs_clarification | SHARP_REVIEW |
| negative | 不要拿起水杯 | needs_clarification | needs_clarification | —（否定） |
| multiple_steps | 拿起水杯然后触碰电脑 | needs_clarification | needs_clarification | —（多步骤） |
| unsupported | 旋转电脑 | needs_clarification | needs_clarification | —（不支持） |
| missing_direction | 把水杯放到电脑 | needs_clarification | needs_clarification | LIQUID_UPRIGHT |

### 5.5 可视化与演示视频

`main.py ... --html results/task.html` 生成自包含 HTML，直接浏览器打开即可：场景物体（包围框叠加在合成图或真实照片上，含液体/易碎/电气/锐利徽标）、任务解析（动作/目标/目的地/方向）、安全约束（按高危/中危着色、含依据与参数）、澄清与禁止项、建议步骤与使用限制。示例见 `results/demo_task.html`、`results/photo_desk1.html`。

演示视频 `results/demo_video.mp4` 由 `tools/make_demo_video.py` 脚本自动生成（非录屏）：用真实照片 + 人工标注跑通程序，取实际 `analyze()` 输出渲染 6 个镜头，再用 ffmpeg 编码为 31 秒、1280×720 的 H.264 视频。生成方法见 `docs/demo_video.md`。

## 6 失效边界与错误分析

- **不支持任意自然语言**：本地解析器只覆盖常用中文单步模板，复杂表达需模型辅助提取，仍需人工审核；
- **视觉与语义判断会出错**：模型可能漏检物体、混淆颜色、输出不合规 JSON；属性未知时系统强制保留 `unknown/null` 而非猜测；
- **数值约束未经实机标定**：10°、0.05 m/s、0.1 m/s² 等均为教学初值，不构成安全认证；
- **不含物理安全保证**：无深度定位、抓取位姿、运动学与轨迹碰撞检测，无法推导可达性与整条轨迹安全。

## 7 真实视觉模型在线实测结果（本机 Ollama `qwen2.5vl:7b`）

本节数据均来自本机真实运行的 Ollama v0.40.15 + `qwen2.5vl:7b`（数据源：`results/vlm_evaluation.csv`、`results/vlm_summary.json`，完整原理与改进前后对比见 `docs/improvement_report.md`）。

### 7.1 测试配置

- 模型与协议：`qwen2.5vl:7b`（Ollama `/api/chat`，`temperature=0`，`num_ctx=8192`，`VLM_RETRIES=1`）；
- 测试集：5 张真实桌面照片（3 张自由许可照片 `photo_desk1~3.jpg` + 2 张新增工位实拍图 `photo_desk4~5.jpg`）× 10 条典型中文操作指令，另附同图连续 3 次稳定性检验；
- 评测命令：`python evaluate_vlm.py --repeats 3`。

### 7.2 改进前后实测指标对比

| 指标 | 改进前（原始适配器） | 改进后（协议归一化+提示词+上下文扩容） |
|---|---:|---:|
| 端到端协议通过率 | 0.0% (0/10) | **100.0%** (10/10) |
| 任务字段正确率（四项全对） | 0.0% (0/10) | **100.0%** (10/10) |
| 状态正确率 | 0.0% (0/10) | **70.0%** (7/10，另 3 例为保守澄清) |
| 危险漏阻止率 | 100.0% (4/4 失败) | **0.0%** (0/4) |
| 安全误阻止率 | — | **0.0%** (0/6) |
| 关键规则漏检率 | 100.0% (17/17 漏检) | **0.0%** (0/17) |
| 同图连续 3 次稳定性 | 0/3 失败 | **3/3 完全一致** |
| 耗时中位数 / P95 | 6,355 ms（报错退出） | **18,494 ms / 53,169 ms** |

### 7.3 实测结论与后续扩充建议

- 经过像素级 `bbox` 归一化、布尔/液体类型温和纠正、多物体提示词与 `num_ctx=8192` 上下文扩容后，`qwen2.5vl:7b` 在 10 条真实桌面照片任务上实现了 100% 协议通过、100% 任务匹配与 0% 危险漏阻止 / 0% 关键规则漏检；
- 3 例状态差异（`p1_place_left`、`p3_pick_cup`、`p3_place_plant`）均源于俯拍/带盖杯体视觉遮挡，模型诚实标注 `contains_liquid=null`，规则库触发保守澄清并提前加上防洒约束，属于安全侧行为；
- 如需进一步做大规模统计，可继续按 `docs/experiment.md` 扩充至 ≥60 条样本（3 类布置 × 10 图 × 2 指令）；若比较「VLM-only」与「VLM＋规则库」，须让同一模型在相同图片与指令下直接输出可执行建议再计分，不得用 `--no-rules` 冒充 VLM-only 基线。

## 8 结论与后续工作

已实现从「人工标注或模型提取」到「待审核任务规范」的完整软件流程，并通过固定样例回归验证了规则库对含液体、易碎、电气、锐利等典型风险的有效性，提供了 JSON、Markdown 与 HTML 三类结构化输出。

后续工作：接入真实视觉模型与桌面照片、RGB-D 深度定位与相机标定、目标抓取位姿与运动学、轨迹碰撞检测与安全滤波器，最终下发到实机并做硬件在环验证。这些模块超出本课程选题（任务解析与安全约束生成）的交付范围。
