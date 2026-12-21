# 项目承接说明（交接文件）

> **文档定位**：本文档是**交接给下一位同学的唯一入口**——当前状态、第一天怎么跑通、每件事该改哪个文件的哪个函数、哪些不能动、验收清单。
> **不承载**：完整设计原理（见 design.md）、实验数据（见 experiment_report.md）、后续排期（见 next_steps.md）。
> **读者**：接手本项目的同学（无需前序背景）。
> **使用方式**：先按第 1 节跑通，再按第 3 节「任务导向表」直接定位到代码。

> 说明：文中行号是撰写时的参考位置，代码改动后会漂移；**以函数名/键名为准**。

---

## 0 一页速览

| 项 | 内容 |
|---|---|
| 项目 | 桌面图像 + 中文指令 → 结构化任务 + 可追溯安全约束 |
| 技术栈 | Python 3.11，运行时不依赖第三方库 |
| 当前状态 | 可运行、35 项测试通过、离线评估完成；**真实视觉模型尚未接入** |
| 你要做的第一件事 | 按第 1 节跑通 5 条命令 |
| 当前最大缺口 | 接模型做在线实验（第 5 节 + `docs/model_service.md`） |
| 三条铁律 | ① 模型只提事实，安全只由规则库决定；② `results/` 是生成物，不要手改；③ 未实测的数字不要写进报告 |

## 1 第一天：5 步跑通（约 30 分钟）

在项目根目录 `desk-safety` 打开 PowerShell。

```powershell
# ① 确认 Python
py -3.11 --version

# ② 跑测试（应显示 Ran 35 tests ... OK）
py -3.11 -m unittest discover -s tests -v

# ③ 跑默认示例 + 可视化
py -3.11 main.py --preset desk --command "把白色陶瓷水杯放到电脑左边" --html results/demo_task.html

# ④ 跑真实照片（人工标注 + 照片叠加）
py -3.11 main.py --scene data/photos/scene_desk1.json --scene-image data/photos/photo_desk1.jpg --command "把水杯放到电脑左边" --html results/photo_desk1.html

# ⑤ 跑离线评估（应输出 73.3% → 100%）
py -3.11 evaluate.py
```

打开 `results/demo_task.html` 和 `results/photo_desk1.html`，应看到：场景图 + 包围框、任务解析、安全约束列表。

**跑不通时**：先看第 7 节「常见坑」；仍不行再看 `docs/verification.md` 的验证记录。

## 2 代码地图（文件 → 职责 → 关键位置）

| 文件 | 职责 | 关键位置（函数 / 常量） |
|---|---|---|
| `main.py` | 命令行入口、三类输出 | `main()`:85、`task_report()`:57、`image_bytes()`:21、`resolve_scene_image()`:44 |
| `safety/core.py` | 校验、解析、匹配、规则、状态 | `validate_scene()`:82、`parse_task()`:136、`match_object()`:168、`analyze()`:200、`load_rules()`:192 |
| `safety/provider.py` | 视觉模型协议与输出校验 | `PROMPT`:16、`recognize()`:78、`decode_image()`:59、`_timeout_seconds()`:33 |
| `safety/visualize.py` | 结果 → 自包含 HTML | `render_html()`:138、`_render_scene()`:72、`CATEGORY_STYLE`:13、`SEVERITY_STYLE`:26 |
| `evaluate.py` | 回归 + 规则消融 | `evaluate()`:12 |
| `data/rules.json` | 7 条安全规则与参数 | 每条规则的 `parameters` |
| `data/scenes.json` | 3 个预置场景 | `scene.objects` |
| `data/evaluation.json` | 15 条回归样例 | 每条样例字段 |
| `data/photos/` | 3 张真实照片 + 标注 | `scene_desk*.json` |
| `tests/` | 35 项测试 | `test_core.py`、`test_cli.py`、`test_provider.py`、`test_visualize.py` |
| `tools/` | 生成示意图/视频（开发期工具） | `generate_scene_images.py`、`make_demo_video.py` |

## 3 「我要做 X」→ 改哪里

| 我要… | 改这个文件 | 具体位置 | 改完要跑 |
|---|---|---|---|
| 调整某条规则的速度/角度/间距 | `data/rules.json` | 对应规则的 `parameters` | 测试 + `evaluate.py` |
| **新增一条安全规则** | `data/rules.json` + `safety/core.py` | 先在 JSON 加规则；再在 `analyze()` 的 `if target and use_rules:` 块（约 241 行）里 `add("新规则ID", ...)` | 测试 + `evaluate.py` |
| 加物体类别或同义词 | `safety/core.py` | `ALIASES`（约 33 行） | 测试 |
| 加颜色 / 材质 | `safety/core.py` | `COLORS`（约 45 行）/ `MATERIALS`（约 49 行） | 测试 |
| **扩展指令动词** | `safety/core.py` | `PLACE_VERBS` / `PICK_VERBS` / `TOUCH_VERBS`（约 29–31 行） | 测试 |
| 扩展方向词 | `safety/core.py` | `DIRECTIONS`（约 52 行）；如需显示名再改 `visualize.py` 的 `DIRECTION_LABEL` | 测试 |
| 改匹配逻辑（如打分） | `safety/core.py` | `match_object()`（168 行） | 测试 + `evaluate.py` |
| 改状态判定优先级 | `safety/core.py` | `analyze()` 末尾 `if reasons / elif issues / else`（约 268–272 行） | 测试 |
| 改输出 JSON 字段 | `safety/core.py` + `main.py` + `visualize.py` | `analyze()` 的 return（约 280 行）；`task_report()`:57；`render_html()`:138 | 测试 |
| 改 Markdown 报告 | `main.py` | `task_report()`（57 行） | 跑示例看 `.md` |
| 改 HTML 样式/布局 | `safety/visualize.py` | `render_html()`（138 行，内联 CSS 在其字符串里）、`CATEGORY_STYLE`:13 | `test_visualize.py` |
| **改模型提示词** | `safety/provider.py` | `PROMPT`（16 行） | `test_provider.py` |
| 改模型超时 | `safety/provider.py` | 环境变量 `VLM_TIMEOUT`；或 `_timeout_seconds()`:33 | — |
| 改评估指标/口径 | `evaluate.py` | `evaluate()`（12 行） | `evaluate.py` |
| 加预置场景 | `data/scenes.json` | 新数组元素，含 `id/title/commands/scene` | 测试 |
| 加回归样例 | `data/evaluation.json` | 新对象，字段见第 4.3 节 | `evaluate.py` |
| 加真实照片 | `data/photos/` | 放图 + 写 `scene_X.json` + 更新该目录 README | `main.py --scene ... --scene-image ...` |
| 重生成示意图 | `tools/generate_scene_images.py` | 直接运行（需 Pillow） | 检查 `data/images/` |
| 重生成演示视频 | `tools/make_demo_video.py` | 直接运行（需 Pillow + ffmpeg） | 检查 `results/demo_video.mp4` |
| 改命令行参数 | `main.py` | `main()` 里的 `argparse` 定义（约 85 行起） | `test_cli.py` |

## 4 数据格式速查

### 4.1 `data/rules.json`

```json
{
  "version": "1.0",
  "parameter_source": "参数来源说明",
  "rules": {
    "LIQUID_UPRIGHT": {
      "type": "pose_motion",          // precondition/pose_motion/grasp/spatial/prohibition
      "severity": "high",             // high/medium/low
      "hard": true,                   // 是否硬约束
      "description": "规则说明",
      "parameters": { "max_tilt_deg": 10 }
    }
  }
}
```

### 4.2 `data/scenes.json`

```json
[{ "id": "desk", "title": "标题", "description": "说明",
   "commands": ["示例指令"],
   "scene": { "objects": [ { "id": "cup1", "category": "cup", "color": "white",
     "material": "ceramic", "contains_liquid": true, "fill_level": "partial",
     "fragile": true, "electrical": false, "sharp": false,
     "bbox": [0.1, 0.2, 0.3, 0.6], "evidence": "可见依据" } ] } }]
```

### 4.3 `data/evaluation.json`

```json
[{ "id": "normal_place", "scene_id": "desk", "command": "把水杯放到电脑左边",
   "action": "place", "target_id": "cup1", "destination_id": "pc1",
   "direction": "left", "status": "ready_for_review",
   "required_rules": ["LIQUID_UPRIGHT"] }]
```

### 4.4 `data/photos/scene_desk1.json`

与 `examples/scene.json` 相同：`{"objects": [...]}`，`bbox` 是相对该照片宽高的归一化坐标。

## 5 接真实视觉模型（当前最大缺口）

1. 读 `docs/model_service.md`（接口契约 + 三种提供方式 + 排错）。
2. 设置环境变量（本机 Ollama 示例）：

```powershell
$env:VLM_PROTOCOL = 'ollama'
$env:VLM_API_URL  = 'http://127.0.0.1:11434/api/chat'
$env:VLM_MODEL    = 'qwen2.5vl:7b'
# 可选：$env:VLM_TIMEOUT = '180'; $env:VLM_NUM_CTX = '8192'
```

3. 冒烟测试：

```powershell
py -3.11 main.py --image data/photos/photo_desk1.jpg --command "把水杯放到电脑左边"
```

4. 验收标准：`source` 为 `vlm_inference`、`scene.objects` 非空、同图连续 3 次成功。
5. 采集实验数据：用 `data/experiment_template.csv` 模板，规范见 `docs/next_steps.md` 第 4 节。

## 6 加测试与验收

- 加测试：在 `tests/` 对应文件里加 `def test_xxx(self)`；核心逻辑放 `test_core.py`，命令行放 `test_cli.py`。
- 每次改完必须保证：`py -3.11 -m unittest discover -s tests` 全绿、`py -3.11 evaluate.py` 退出码 0。
- 评估口径：任务字段正确率、状态正确率、关键规则漏检率；**不要把离线回归写成视觉精度**。
- 提交前对照 `docs/next_steps.md` 第 8 节清单。

## 7 常见坑

| 现象 | 原因 / 处理 |
|---|---|
| C 盘装不下 Ollama | 先设 `OLLAMA_MODELS` 到 D/E 盘再拉模型 |
| `尚未配置视觉模型` | 环境变量不在当前窗口，或没设 `VLM_API_URL`/`VLM_MODEL` |
| 模型首次响应很慢 | 调大 `VLM_TIMEOUT`（默认 90 秒） |
| JSON 读取失败 | 用 UTF-8（可带 BOM）；注意逗号、双引号 |
| 路径含空格报错 | 命令里给路径加引号 |
| 输出覆盖了输入 | 程序会拒绝；换输出文件名 |
| 目标匹配不到 | 检查指令里的类别/颜色/材质是否与标注一致；系统不会为匹配而忽略颜色 |
| 跑了 `--no-rules` 就以为做了 VLM-only 对比 | 不对，那只是同一解析器的消融 |
| bbox 当机器人坐标用 | 不行，bbox 只是图像归一化框 |

## 8 交接检查表（接手时逐项确认）

- [ ] 第 1 节 5 条命令全部跑通
- [ ] 能打开并看懂 `results/demo_task.html`
- [ ] 知道「加规则」改 `rules.json` + `core.py` 的哪一块
- [ ] 知道「加类别」改 `core.py` 的 `ALIASES` 与 `provider.py` 的 `PROMPT`
- [ ] 知道接模型要配哪 3 个必填环境变量
- [ ] 拿到了模型服务信息（地址/模型名/Key）或明确「暂无」
- [ ] 明确 `docs/source/`、`results/` 不要手改
- [ ] 知道下一步看 `docs/next_steps.md`

## 9 不要动 / 不要承诺

- **不要动** `docs/source/`（原始资料副本，只读）。
- **不要手改** `results/`（生成物，重跑命令即可重建）。
- **不要**让模型直接决定安全参数或阈值；安全结论只能来自 `rules.json`。
- **不要**把 10°、0.05 m/s 等教学初值当成实机安全参数。
- **不要**在未实测时宣称识别准确率或推理耗时。

## 10 交接记录（填写后随项目一起提交）

| 项 | 内容 |
|---|---|
| 原负责人 | ________ |
| 接手人 | ________ |
| 交接日期 | ________ |
| 当前进度 | 阶段 __（见 `docs/next_steps.md`） |
| 模型服务 | 有 / 无；地址与模型名：________ |
| 已知问题 | ________ |
| 特别提醒 | ________ |

---

**建议阅读顺序**：本篇 → `docs/project_overview.md`（全貌）→ `docs/file_index.md`（查文件）→ `docs/design.md`（改代码前）→ `docs/next_steps.md`（定下一步）。
