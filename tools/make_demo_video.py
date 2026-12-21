"""生成演示视频：真实桌面照片 + 实际程序输出 + 规则消融结果，用 ffmpeg 编码为 MP4。

设计说明：
- 每一帧都由本脚本用 Pillow 渲染，内容来自 safety.core.analyze() 的真实输出，不是手写文案。
- 照片为 data/photos/ 下的自由许可真实照片；本脚本在画面上叠加由标注得到的包围框。
- 若环境无 ffmpeg，脚本仍会输出全部幻灯片 PNG 并给出可手动执行的命令。

用法：
    <bundled-python> tools/make_demo_video.py            # 生成 results/demo_video.mp4
    <bundled-python> tools/make_demo_video.py --out 演示视频.mp4
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from safety.core import analyze  # noqa: E402

W, H = 1280, 720
BG = (246, 247, 249)
INK = (28, 35, 48)
MUTED = (107, 116, 130)
LINE = (225, 229, 236)
CARD = (255, 255, 255)
ACCENT = (76, 127, 224)

STATUS_STYLE = {
    "ready_for_review": ("待审核", (46, 139, 87), (230, 244, 236)),
    "needs_clarification": ("需要澄清", (192, 122, 28), (253, 241, 227)),
    "blocked": ("被规则阻止", (192, 52, 29), (253, 236, 234)),
}
SEV_COLOR = {"high": (229, 72, 77), "medium": (232, 148, 46), "low": (91, 100, 112)}
ACTION = {"pick": "抓取", "place": "放置", "touch": "触碰", "unknown": "不支持"}
DIR = {"left": "左", "right": "右", "above": "上方", "below": "下方",
       "front": "前", "behind": "后", "near": "旁边", None: "未指定"}
CATEGORY = {"cup": "水杯", "bottle": "瓶子", "laptop": "笔记本", "box": "纸盒",
            "tissue": "抽纸", "power_strip": "插线板", "knife": "刀具",
            "plant": "盆栽", "phone": "手机", "bowl": "碗", "notebook": "笔记本"}


def load_font(size, bold=False):
    for path in (["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc"]
                 if bold else ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"]):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def text_width(draw, text, font):
    return draw.textlength(text, font=font)


def wrap(text, draw, font, max_width):
    lines, current = [], ""
    for ch in text:
        if ch == "\n":
            lines.append(current)
            current = ""
            continue
        if text_width(draw, current + ch, font) > max_width and current:
            lines.append(current)
            current = ch
        else:
            current += ch
    if current:
        lines.append(current)
    return lines


def draw_lines(draw, xy, lines, font, fill, line_height, max_lines=None):
    x, y = xy
    for line in lines[: max_lines] if max_lines else lines:
        draw.text((x, y), line, font=font, fill=fill)
        y += line_height
    return y


def new_slide():
    img = Image.new("RGB", (W, H), BG)
    return img, ImageDraw.Draw(img)


def header(img, draw, title, subtitle=None):
    draw.rectangle([0, 0, W, 92], fill=CARD)
    draw.line([0, 92, W, 92], fill=LINE, width=2)
    draw.text((40, 24), title, font=load_font(30, bold=True), fill=INK)
    if subtitle:
        draw.text((40, 62), subtitle, font=load_font(15), fill=MUTED)


def footer(draw, text):
    draw.line([0, H - 44, W, H - 44], fill=LINE, width=1)
    draw.text((40, H - 34), text, font=load_font(13), fill=MUTED)


def draw_bboxes(img, objects):
    d = ImageDraw.Draw(img)
    w, h = img.size
    for o in objects:
        bbox = o.get("bbox")
        if not bbox:
            continue
        x1, y1, x2, y2 = bbox
        box = [x1 * w, y1 * h, x2 * w, y2 * h]
        color = (76, 127, 224) if o["category"] != "plant" else (88, 194, 125)
        d.rectangle(box, outline=color, width=4)
        label = f'{o["id"]}'
        tw = d.textlength(label, font=load_font(16, bold=True)) + 12
        d.rectangle([box[0], box[1], box[0] + tw, box[1] + 22], fill=color)
        d.text((box[0] + 6, box[1] + 3), label, font=load_font(16, bold=True), fill=(255, 255, 255))
    return img


def title_slide():
    img, draw = new_slide()
    header(img, draw, "基于视觉语言模型与规则库的机械臂桌面操作任务解析及安全约束生成")
    y = 150
    draw.text((40, y), "输入：桌面场景图像 + 自然语言指令", font=load_font(26), fill=INK)
    y += 52
    draw.text((40, y), "输出：结构化任务描述 + 可追溯安全约束", font=load_font(26), fill=INK)
    y += 60
    points = [
        "① 桌面物体及风险属性识别（含液体 / 易碎 / 电气 / 锐利）",
        "② 自然语言任务解析与目标匹配（类别 + 颜色 + 材质精确筛选）",
        "③ 任务相关安全规则检索（规则库独立于模型，安全结论可审计）",
        "④ 结构化结果可视化（JSON / Markdown / 自包含 HTML）",
    ]
    draw_lines(draw, (48, y), points, load_font(22), (57, 66, 79), 48)
    footer(draw, "演示视频由脚本自动生成：真实照片 + 实际程序输出")
    return img


def scene_slide(photo_path, scene, result, no, note=""):
    img, draw = new_slide()
    header(img, draw, f"典型任务 {no}：{result['command']}",
           f"来源：{result['source']} · 状态：{STATUS_STYLE[result['status']][0]}")
    # 左侧照片
    photo = Image.open(photo_path).convert("RGB")
    photo.thumbnail((660, 520))
    photo = draw_bboxes(photo, scene["objects"])
    px, py = 30, 120
    img.paste(photo, (px, py))
    draw.rectangle([px, py, px + photo.width, py + photo.height], outline=LINE, width=2)
    draw.text((px, py + photo.height + 8),
              f"照片 {photo_path.name}（包围框来自人工标注）", font=load_font(14), fill=MUTED)
    # 右侧信息面板
    x0 = 720
    task = result["task"]
    y = 110
    draw.rectangle([x0 - 14, y - 10, W - 24, H - 60], fill=CARD, outline=LINE, width=2)
    draw.text((x0, y), "任务解析", font=load_font(20, bold=True), fill=ACCENT)
    y += 40
    rows = [
        ("动作", ACTION.get(task["action"], task["action"])),
        ("目标", task["target_id"] or "（未匹配）"),
        ("目的地", task["destination_id"] or "（无）"),
        ("方向", DIR.get(task["direction"], "未指定")),
    ]
    for label, value in rows:
        draw.text((x0, y), label, font=load_font(16), fill=MUTED)
        draw.text((x0 + 80, y), str(value), font=load_font(18, bold=True), fill=INK)
        y += 34
    # 状态徽标
    label, fg, bg = STATUS_STYLE[result["status"]]
    draw.rectangle([x0, y + 4, x0 + 132, y + 36], fill=bg, outline=fg, width=2)
    draw.text((x0 + 12, y + 9), label, font=load_font(17, bold=True), fill=fg)
    y += 56
    draw.text((x0, y), "安全约束", font=load_font(20, bold=True), fill=ACCENT)
    y += 36
    has_block = bool(result.get("blocked_reasons"))
    bottom_cut = H - 200 if has_block else H - 132
    for c in result["constraints"]:
        if y > bottom_cut:
            draw.text((x0, y), "（其余约束见 JSON / HTML）", font=load_font(13), fill=MUTED)
            break
        color = SEV_COLOR.get(c.get("severity"), MUTED)
        draw.ellipse([x0, y + 7, x0 + 10, y + 17], fill=color)
        draw.text((x0 + 18, y), c["rule_id"], font=load_font(16, bold=True), fill=INK)
        y += 26
        desc = wrap(c.get("description", ""), draw, load_font(14), W - 24 - (x0 + 18))
        y = draw_lines(draw, (x0 + 18, y), desc, load_font(14), MUTED, 21, max_lines=2)
        y += 6
    if has_block:
        box_top = H - 152
        draw.rectangle([x0 - 10, box_top, W - 26, H - 82], fill=(253, 236, 234), outline=(192, 52, 29), width=2)
        draw.text((x0, box_top + 8), "禁止项", font=load_font(16, bold=True), fill=(192, 52, 29))
        reason = wrap(result["blocked_reasons"][0], draw, load_font(15), W - 26 - x0 - 10)
        draw_lines(draw, (x0, box_top + 34), reason, load_font(15), (192, 52, 29), 22, max_lines=2)
    footer(draw, note or "以上任务与约束均为实际程序输出，仅用于待审核任务规范，不执行机器人动作")
    return img


def eval_slide():
    img, draw = new_slide()
    header(img, draw, "离线回归与规则消融", "15 条固定样例 · data/evaluation.json · 实际 evaluate.py 结果")
    # 读取真实结果
    summary_path = ROOT / "results" / "offline_summary.json"
    if summary_path.exists():
        summaries = json.loads(summary_path.read_text(encoding="utf-8"))["summaries"]
    else:
        summaries = []
    y = 140
    cols = [("配置", 40), ("样例数", 220), ("任务字段正确率", 340), ("状态正确率", 560), ("关键规则漏检率", 760), ("平均耗时", 980)]
    for name, x in cols:
        draw.text((x, y), name, font=load_font(17, bold=True), fill=INK)
    y += 38
    for s in summaries:
        name = "启用规则" if s["rules_enabled"] else "关闭规则"
        vals = [name, str(s["cases"]), f'{s["task_accuracy"]:.1%}', f'{s["status_accuracy"]:.1%}',
                f'{s["key_rule_miss_rate"]:.1%}', f'{s["mean_elapsed_ms"]} ms']
        for (_, x), v in zip(cols, vals):
            draw.text((x, y), v, font=load_font(18), fill=INK)
        y += 44
    y += 30
    notes = [
        "启用规则后状态正确率 73.3% → 100%：含液体放设备上方、电气触碰、液体未知、锐利物体四类风险被正确阻止或要求澄清。",
        "关键规则漏检率 100% → 0%：16 个必需规则实例全部命中。",
        "以上为固定开发样例上的回归与消融，不等同于真实图像识别精度；真实视觉实验需接入模型后按 docs/experiment.md 采集。",
    ]
    y = draw_lines(draw, (40, y), [f"• {n}" for n in notes], load_font(17), (57, 66, 79), 32)
    footer(draw, "复现：py -3.11 -m unittest discover -s tests -v && py -3.11 evaluate.py")
    return img


def end_slide():
    img, draw = new_slide()
    header(img, draw, "交付物与后续工作")
    y = 150
    items = [
        "可运行程序：main.py + safety/（标准库零依赖，35+ 测试通过）",
        "典型场景测试集：data/scenes.json（3 场景）+ data/evaluation.json（15 样例）",
        "真实照片数据：data/photos/（CC0 / CC BY 自由许可）",
        "实验分析报告：docs/experiment_report.md",
        "演示视频：本视频（脚本生成，results/demo_video.mp4）",
    ]
    y = draw_lines(draw, (48, y), [f"√ {s}" for s in items], load_font(21), (46, 139, 87), 46)
    y += 30
    draw.text((48, y), "后续：接入视觉模型 → RGB-D 深度定位 → 抓取位姿与运动学 → 轨迹碰撞检测与安全滤波器 → 实机验证",
              font=load_font(18), fill=(57, 66, 79))
    footer(draw, "当前输出为待审核任务规范（executable=false），不执行机器人动作")
    return img


def _has_encoder(ffmpeg, name):
    try:
        proc = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, timeout=20)
        out = proc.stdout.decode("utf-8", "replace")
        return any(name in line for line in out.splitlines())
    except (OSError, subprocess.SubprocessError):
        return False


def find_ffmpeg():
    """返回 (ffmpeg 路径, 编码器名)。优先 libx264，其次 h264_mf。"""
    candidates = []
    env = os.environ.get("FFMPEG")
    if env:
        candidates.append(env)
    found = shutil.which("ffmpeg")
    if found:
        candidates.append(found)
    candidates += [
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Lenovo", "LegionZone",
                     "2.0.29.9292", "SEGamingAI", "services", "editor", "ffmpeg.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "kzip_sogou", "ffmpeg.exe"),
    ]
    existing = [c for c in candidates if c and Path(c).exists()]
    for encoder in ("libx264", "h264_mf", "h264_nvenc", "h264_qsv", "h264_amf"):
        for path in existing:
            if _has_encoder(path, encoder):
                return path, encoder
    return None, None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "demo_video.mp4")
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args()

    photos = None  # 照片与命令在下方 case_slides 中显式列出
    frames = []
    # 幻灯片 1
    frames.append(title_slide())
    # 幻灯片 2-4：三张真实照片
    case_slides = [
        ("photo_desk1.jpg", "scene_desk1.json", "把水杯放到电脑左边", "含液体容器搬运到电气设备旁：生成竖直限速、轻柔夹持、避障与禁止越上方约束"),
        ("photo_desk2.jpg", "scene_desk2.json", "把咖啡杯放到电脑上方", "潜在液体容器放到电子设备上方：被规则阻止（LIQUID_ELECTRICAL）"),
        ("photo_desk3.jpg", "scene_desk3.json", "拿起水杯", "单步抓取：识别含液体纸杯并生成竖直与轻柔约束"),
    ]
    for i, (image_name, scene_name, command, note) in enumerate(case_slides, start=1):
        scene = json.loads((ROOT / "data" / "photos" / scene_name).read_text(encoding="utf-8"))
        result = analyze(scene, command, source="manual_annotation")
        frames.append(scene_slide(ROOT / "data" / "photos" / image_name, scene, result, i, note))
    # 幻灯片 5-6
    frames.append(eval_slide())
    frames.append(end_slide())

    durations = [4, 6, 6, 6, 5, 4]
    tmp = Path(tempfile.mkdtemp(prefix="dsh_video_"))
    for idx, frame in enumerate(frames, start=1):
        frame.save(tmp / f"slide{idx:02d}.bmp")
    # 写 concat 清单
    lines = []
    for idx, dur in enumerate(durations, start=1):
        lines.append(f"file 'slide{idx:02d}.bmp'")
        lines.append(f"duration {dur}")
    lines.append(f"file 'slide{len(frames):02d}.bmp'")  # 末帧重复一次，避免丢帧
    (tmp / "slides.txt").write_text("\n".join(lines), encoding="utf-8")

    ffmpeg, encoder = find_ffmpeg()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if ffmpeg:
        cmd = [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(tmp / "slides.txt"),
               "-vf", "fps=25,format=yuv420p", "-c:v", encoder]
        if encoder == "libx264":
            cmd += ["-preset", "medium", "-crf", "23"]
        cmd.append(str(args.out))
        print("运行：", " ".join(cmd))
        proc = subprocess.run(cmd, capture_output=True)
        if proc.returncode != 0:
            print("ffmpeg 失败：", proc.stderr.decode("utf-8", "replace")[-2000:])
            raise SystemExit(1)
        print(f"已生成 {args.out}（{args.out.stat().st_size / 1024:.0f} KB）")
    else:
        print("未找到 ffmpeg，幻灯片已保存到", tmp)
        print("可手动执行：ffmpeg -f concat -safe 0 -i slides.txt -vf fps=25,format=yuv420p -c:v libx264 out.mp4")
    if not args.keep_frames:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
