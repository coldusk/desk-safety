# 演示视频说明

> **文档定位**：本文档承载**演示视频的说明**——已生成视频的内容与生成方法、手动复现命令、若需真人录屏的分镜脚本。
> **不承载**：实验指标（见 experiment_report.md）、程序参数全集（见 README.md）。
> **读者**：答辩准备者。
> **相关**：[project_overview.md](project_overview.md)、[experiment_report.md](experiment_report.md)。

演示视频目标：在 1 分钟内完整展示「真实桌面照片 + 自然语言指令 → 任务解析 → 安全约束 → 可视化」的闭环，让答辩评委看到程序确实可运行、输出可读、安全逻辑可追溯。

## 一、已生成视频（推荐直接使用）

`results/demo_video.mp4` 由脚本**自动生成**，不是录屏，内容全部来自真实程序输出：

- 时长 31 秒，1280×720，25 fps，H.264。
- 6 个镜头：项目标题 → 三张真实桌面照片的典型任务（正常放置 / 被规则阻止 / 单步抓取）→ 离线回归与规则消融 → 交付物与后续工作。
- 三张照片来自 Wikimedia Commons（CC0 / CC BY 2.0），见 `data/photos/README.md`；画面上的包围框来自 `data/photos/scene_*.json` 的人工标注；任务与约束来自 `safety.core.analyze()` 的真实输出。

重新生成：

```powershell
# 需要 Pillow 与支持 PNG 解码的 ffmpeg；脚本会自动挑选可用 ffmpeg
<bundled-python> tools/make_demo_video.py
```

若环境没有 ffmpeg，脚本会把 6 张幻灯片保存到临时目录并打印可手动执行的 ffmpeg 命令。

## 二、手动复现（答辩现场演示用）

```powershell
# 真实照片 + 人工标注 + HTML 可视化
py -3.11 main.py --scene data/photos/scene_desk1.json --scene-image data/photos/photo_desk1.jpg --command "把水杯放到电脑左边" --html results/photo_desk1.html
py -3.11 main.py --scene data/photos/scene_desk2.json --scene-image data/photos/photo_desk2.jpg --command "把咖啡杯放到电脑上方" --html results/photo_desk2_blocked.html
py -3.11 main.py --scene data/photos/scene_desk3.json --scene-image data/photos/photo_desk3.jpg --command "拿起水杯" --html results/photo_desk3.html

# 预置场景（合成图）与规则消融
py -3.11 main.py --preset desk --command "把水杯放到电脑上方" --html results/blocked.html
py -3.11 main.py --preset ambiguity --command "拿起水杯" --html results/ambiguity.html
py -3.11 main.py --preset uncertainty --command "触碰插线板" --html results/uncertainty_touch.html

# 一键回归（证明可复现）
py -3.11 -m unittest discover -s tests -v
py -3.11 evaluate.py
```

接入真实视觉模型后，把 `--scene ... --scene-image ...` 换成 `--image data/photos/photo_desk1.jpg`，其余不变。配置方法见 `docs/model_service.md`。

## 三、若需真人录屏的补充分镜

| 镜头 | 时长 | 画面 | 解说要点 |
|---|---|---|---|
| 1 开场 | 10s | 项目目录 / README | 一句话点题：模型提取事实、规则库决定安全，输出结构化任务与约束。 |
| 2 真实场景 | 15s | `data/photos/photo_desk1.jpg` + `results/photo_desk1.html` | 展示真实照片、包围框、任务解析与约束。 |
| 3 风险任务 | 15s | `results/photo_desk2_blocked.html` | 潜在液体放到电子设备上方被规则阻止，展示禁止项与证据链。 |
| 4 歧义与未知 | 15s | `results/ambiguity.html`、`results/uncertainty_liquid.html` | 多候选澄清；液体未知被保守处理为潜在含液体。 |
| 5 回归与消融 | 15s | `results/offline_report.md` | 状态正确率 73.3%→100%、关键规则漏检率 100%→0%。 |
| 6 收尾 | 10s | 交付物 | 模型提取事实、规则库决定安全；后续接深度定位与运动规划。 |

## 四、交付物对照

| 题目要求 | 落点 |
|---|---|
| 可运行程序 | `main.py` + `safety/` + `data/`，标准库零依赖 |
| 典型场景测试集 | `data/scenes.json`（3 场景）+ `data/evaluation.json`（15 样例）+ `data/photos/`（3 张真实照片） |
| 实验分析报告 | `docs/experiment_report.md` |
| 演示视频 | `results/demo_video.mp4`（脚本自动生成）+ 本文件的手动分镜 |
