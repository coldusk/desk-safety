"""生成典型桌面场景合成示意图（PNG），供演示、报告与可视化叠加使用。

一次性资产生成脚本，需要 Pillow（本项目运行时代码不依赖它）。
场景物体包围框与 data/scenes.json 中的 bbox 一致，保证 HTML 可视化叠加时对齐。

用法（任选其一）：
    python tools/generate_scene_images.py                # 用当前解释器
    <bundled-python> tools/generate_scene_images.py      # 用打包环境（含 Pillow）

输出：data/images/{desk,ambiguity,uncertainty}.png
"""
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]

COLOR_RGB = {
    "white": (243, 243, 243), "red": (203, 74, 66), "blue": (72, 120, 220),
    "green": (74, 160, 96), "black": (45, 47, 52), "silver": (176, 182, 192),
    "brown": (146, 106, 64), "yellow": (224, 186, 60), "unknown": (170, 175, 182),
}
CATEGORY_HINT = {
    "cup": "杯", "bottle": "瓶", "laptop": "笔记本", "box": "纸盒", "tissue": "抽纸",
    "power_strip": "插线板", "knife": "刀", "plant": "盆栽", "phone": "手机", "bowl": "碗",
}
RISK_TAG = {"liquid": "含液体", "fragile": "易碎", "electrical": "电气", "sharp": "锐利"}

W, H = 1000, 700
MARGIN = 40


def load_font(size):
    candidates = [
        "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simsun.ttc",
        "C:/Windows/Fonts/arial.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def draw_object(draw, obj, font, small):
    bbox = obj.get("bbox") or [0.05, 0.05, 0.2, 0.2]
    x1, y1 = MARGIN + bbox[0] * (W - 2 * MARGIN), MARGIN + bbox[1] * (H - 2 * MARGIN)
    x2, y2 = MARGIN + bbox[2] * (W - 2 * MARGIN), MARGIN + bbox[3] * (H - 2 * MARGIN)
    fill = COLOR_RGB.get(obj.get("color"), COLOR_RGB["unknown"])
    outline = tuple(max(0, c - 60) for c in fill)
    draw.rounded_rectangle([x1, y1, x2, y2], radius=10, fill=fill, outline=outline, width=3)
    cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
    label = CATEGORY_HINT.get(obj.get("category"), obj.get("category", ""))
    # 主标签（物体类别）
    draw.text((cx, cy - 14), label, fill=(30, 33, 40), font=font, anchor="mm")
    # 物体 id
    draw.text((cx, cy + 10), obj["id"], fill=(90, 96, 106), font=small, anchor="mm")
    # 风险标签
    tags = []
    if obj.get("contains_liquid") is True:
        tags.append(("液", (37, 123, 216)))
    if obj.get("fragile") is True:
        tags.append(("脆", (122, 91, 184)))
    if obj.get("electrical") is True:
        tags.append(("电", (201, 154, 16)))
    if obj.get("sharp") is True:
        tags.append(("锐", (192, 52, 29)))
    for i, (text, color) in enumerate(tags):
        draw.text((x1 + 14 + i * 24, y1 + 12), text, fill=color, font=small, anchor="lm")


def render_scene(scene, out_path):
    img = Image.new("RGB", (W, H), (247, 244, 239))
    draw = ImageDraw.Draw(img)
    # 桌面木质纹理
    for y in range(MARGIN, H - MARGIN, 6):
        draw.line([(MARGIN, y), (W - MARGIN, y)], fill=(235, 228, 216), width=3)
    draw.rectangle([MARGIN, MARGIN, W - MARGIN, H - MARGIN], outline=(176, 156, 130), width=4)
    font = load_font(22)
    small = load_font(14)
    title = load_font(30)
    for obj in scene["objects"]:
        draw_object(draw, obj, font, small)
    draw.text((MARGIN, 12), scene.get("title", "桌面场景示意图"), fill=(60, 64, 72), font=title, anchor="lm")
    img.save(out_path)
    return out_path


def main():
    scenes = json.loads((ROOT / "data/scenes.json").read_text(encoding="utf-8"))
    out_dir = ROOT / "data" / "images"
    out_dir.mkdir(parents=True, exist_ok=True)
    for s in scenes:
        path = out_dir / f"{s['id']}.png"
        render_scene({"title": s["title"], "objects": s["scene"]["objects"]}, path)
        print(f"已生成 {path}")
    # 图例说明
    legend = (out_dir / "README.md")
    legend.write_text(
        "# 场景图像说明\n\n"
        "本目录中的 PNG 为**合成示意图**（由 tools/generate_scene_images.py 生成），"
        "用于离线演示、HTML 可视化叠加与报告插图，**不是真实相机照片**。\n\n"
        "物体矩形框与 data/scenes.json 中同名场景的 bbox 归一化坐标一致，"
        "因此 safety/visualize.py 生成的 HTML 能把包围框精确叠加到这些图上。\n\n"
        "接入真实桌面照片时，用 `main.py --image 照片路径 --command 指令` 并配置视觉模型，"
        "即可替换这里的合成图，无需修改任何代码。\n",
        encoding="utf-8")
    print(f"已生成 {legend}")


if __name__ == "__main__":
    main()
