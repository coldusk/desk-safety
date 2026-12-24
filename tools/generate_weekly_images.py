"""生成六周周报所需的配图（架构图、路线图、矩阵、示例、决策、评估、测试分布）。

一次性资产生成脚本，需要 Pillow；运行时程序不依赖它。
输出目录：docs/weekly/images/
"""
import json
import math
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "weekly" / "images"
W = 1200

INK = (28, 35, 48)
MUTED = (107, 116, 130)
LINE = (228, 232, 238)
BG = (246, 247, 249)
CARD = (255, 255, 255)
BLUE = (76, 127, 224)
GREEN = (46, 139, 87)
ORANGE = (232, 148, 46)
RED = (192, 52, 29)
PURPLE = (122, 91, 184)


def font(size, bold=False):
    for path in (["C:/Windows/Fonts/msyhbd.ttc", "C:/Windows/Fonts/msyh.ttc"]
                 if bold else ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"]):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def text(draw, xy, s, size=18, fill=INK, bold=False, anchor="la"):
    draw.text(xy, s, font=font(size, bold), fill=fill, anchor=anchor)


def wrap(draw, s, f, max_width):
    lines, cur = [], ""
    for ch in s:
        if ch == "\n":
            lines.append(cur); cur = ""; continue
        if draw.textlength(cur + ch, font=f) > max_width and cur:
            lines.append(cur); cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def box(draw, xy, fill=CARD, outline=LINE, radius=14, width=2):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)


def arrow(draw, p1, p2, color=BLUE, width=3):
    draw.line([p1, p2], fill=color, width=width)
    ang = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
    L = 12
    draw.polygon([p2,
                  (p2[0] - L * math.cos(ang - 0.5), p2[1] - L * math.sin(ang - 0.5)),
                  (p2[0] - L * math.cos(ang + 0.5), p2[1] - L * math.sin(ang + 0.5))], fill=color)


def canvas(h, title, subtitle=None):
    img = Image.new("RGB", (W, h), BG)
    d = ImageDraw.Draw(img)
    text(d, (50, 30), title, 32, INK, True)
    if subtitle:
        text(d, (50, 74), subtitle, 16, MUTED)
    d.line([(50, 100), (W - 50, 100)], fill=LINE, width=2)
    return img, d


def chip(d, x, y, w, h, label, fill=(238, 242, 250), outline=(200, 212, 236), fg=INK, size=15):
    box(d, [x, y, x + w, y + h], fill, outline, 10, 1)
    d.text((x + w / 2, y + h / 2), label, font=font(size), fill=fg, anchor="mm")


def fig_architecture():
    img, d = canvas(780, "系统架构与数据流", "输入 → 感知解析 → 安全推理 → 结构化输出；模型只提事实，规则库决定安全")
    bands = [
        ("① 输入", ["桌面场景图像", "自然语言指令"], 120),
        ("② 感知与解析", ["视觉模型 / 人工标注", "场景协议校验", "任务解析与目标匹配"], 280),
        ("③ 安全推理", ["规则库检索（7 条）", "状态判定：blocked / 澄清 / 待审核"], 440),
        ("④ 输出", ["JSON 任务规范", "Markdown 报告", "HTML 可视化"], 600),
    ]
    f = font(15)
    for bi, (label, chips, y) in enumerate(bands):
        box(d, [80, y, W - 80, y + 110], CARD, LINE, 16, 2)
        box(d, [84, y + 4, 84 + 210, y + 106], (232, 240, 255), (200, 212, 236), 12, 1)
        d.text((84 + 105, y + 55), label, font=font(20, True), fill=BLUE, anchor="mm")
        gap = 16
        avail = (W - 80) - 310 - 10
        widths = [d.textlength(c, font=f) + 34 for c in chips]
        total = sum(widths) + gap * (len(chips) - 1)
        if total > avail:
            scale = (avail - gap * (len(chips) - 1)) / sum(widths)
            widths = [w * scale for w in widths]
        x = 310
        for c, cw in zip(chips, widths):
            box(d, [x, y + 30, x + cw, y + 80], (238, 242, 250), (200, 212, 236), 10, 1)
            lines = wrap(d, c, f, cw - 20)[:2]
            ty = y + 55 - (len(lines) - 1) * 10
            for ln in lines:
                d.text((x + cw / 2, ty), ln, font=f, fill=INK, anchor="mm")
                ty += 20
            x += cw + gap
        if bi < len(bands) - 1:
            arrow(d, (600, y + 110), (600, y + 130), BLUE, 3)
    img.save(OUT / "w1_architecture.png")


def fig_roadmap():
    img, d = canvas(440, "六周实施路线图", "从需求与设计，到规则、解析、约束、实验与交付")
    xs = [120 + i * 192 for i in range(6)]
    y = 220
    d.line([(xs[0], y), (xs[-1], y)], fill=(180, 196, 220), width=4)
    weeks = [("W1", "需求与\n系统设计"), ("W2", "场景与\n规则库"), ("W3", "任务解析\n与目标匹配"),
             ("W4", "安全约束\n与可视化"), ("W5", "模型接入\n与实验"), ("W6", "测试文档\n与交付")]
    colors = [BLUE, GREEN, ORANGE, PURPLE, RED, (60, 72, 88)]
    for i, (wk, theme) in enumerate(weeks):
        x = xs[i]
        d.ellipse([x - 17, y - 17, x + 17, y + 17], fill=colors[i], outline=CARD, width=4)
        d.text((x, y - 48), wk, font=font(20, True), fill=colors[i], anchor="mm")
        d.multiline_text((x, y + 52), theme, font=font(16), fill=INK, anchor="ma", align="center", spacing=4)
    text(d, (50, 380), "每周交付：可运行产物 + 文档 + 验证记录；第 6 周形成完整交付包", 15, MUTED)
    img.save(OUT / "w1_roadmap.png")


def fig_matrix():
    img, d = canvas(720, "场景物体 × 安全规则矩阵", "● 直接触发    ○ 当其为非目标障碍物时触发")
    cols = ["水杯", "瓶子", "纸盒", "笔记本", "插线板", "刀具"]
    rules = [
        ("WORKSPACE", "前置条件", ["●"] * 6),
        ("LIQUID_UPRIGHT", "姿态/运动", ["●", "●", "", "", "", ""]),
        ("FRAGILE_GENTLE", "抓取", ["●", "", "", "●", "", ""]),
        ("AVOID_CONTACT", "空间", ["○"] * 6),
        ("LIQUID_ELECTRICAL", "空间", ["", "", "", "●", "●", ""]),
        ("SHARP_REVIEW", "前置条件", ["", "", "", "", "", "●"]),
        ("ELECTRICAL_TOUCH", "禁止", ["", "", "", "●", "●", ""]),
    ]
    x0, y0 = 60, 130
    roww = 66
    name_w = 360
    col_w = 120
    # 表头
    for j, c in enumerate(cols):
        d.text((x0 + name_w + col_w * j + col_w / 2, y0), c, font=font(17, True), fill=INK, anchor="mm")
    d.line([(x0 + name_w, y0 + 24), (x0 + name_w + col_w * 6, y0 + 24)], fill=LINE, width=2)
    for i, (rule, rtype, marks) in enumerate(rules):
        y = y0 + 40 + i * roww
        if i % 2 == 0:
            d.rectangle([x0, y - roww / 2 + 6, x0 + name_w + col_w * 6, y + roww / 2 - 6], fill=(250, 251, 253))
        d.text((x0 + 10, y), rule, font=font(16, True), fill=INK, anchor="lm")
        d.text((x0 + 10, y + 20), rtype, font=font(12), fill=MUTED, anchor="lm")
        for j, m in enumerate(marks):
            cx = x0 + name_w + col_w * j + col_w / 2
            if m == "●":
                d.ellipse([cx - 10, y - 10, cx + 10, y + 10], fill=BLUE)
            elif m == "○":
                d.ellipse([cx - 9, y - 9, cx + 9, y + 9], outline=ORANGE, width=3)
    d.line([(x0 + name_w, y0 + 30), (x0 + name_w, y0 + 40 + 7 * roww - 6)], fill=LINE, width=1)
    img.save(OUT / "w2_matrix.png")


def fig_parse():
    img, d = canvas(640, "指令解析与目标匹配示例", "一条中文指令如何变成动作 / 目标 / 目的地 / 方向")
    steps = [
        ("输入指令", "把白色陶瓷水杯放到电脑左边", BLUE),
        ("① 动作识别", "放到 → place（放置）", GREEN),
        ("② 字段切分", "目标：白色陶瓷水杯 ｜ 目的地：电脑 ｜ 方向：左边（观察者视角）", ORANGE),
        ("③ 场景匹配", "目标 → cup1（白色 / 陶瓷 / 含液体）  目的地 → pc1（银色 / 金属 / 电气）", PURPLE),
        ("④ 结构化输出", '{"action":"place","target_id":"cup1","destination_id":"pc1","direction":"left"}', (60, 72, 88)),
    ]
    y = 130
    for i, (label, content, color) in enumerate(steps):
        h = 78 if i != 4 else 84
        box(d, [70, y, W - 70, y + h], CARD, LINE, 12, 2)
        d.rectangle([70, y, 74, y + h], fill=color)
        d.text((92, y + h / 2), label, font=font(17, True), fill=color, anchor="lm")
        f = font(14 if i == 4 else 16)
        lines = wrap(d, content, f, W - 70 - 260)
        d.multiline_text((260, y + 14), "\n".join(lines[:3]), font=f, fill=INK, spacing=6)
        if i < len(steps) - 1:
            arrow(d, (W / 2, y + h), (W / 2, y + h + 18), color, 3)
        y += h + 18
    img.save(OUT / "w3_parse.png")


def fig_constraints():
    img, d = canvas(760, "安全约束生成逻辑", "目标属性与环境关系 → 规则 → 约束；禁止项优先于澄清，澄清优先于待审核")
    rows = [
        ("已匹配目标", "WORKSPACE 工作空间与急停", BLUE),
        ("含液体 / 液体状态未知", "LIQUID_UPRIGHT 保持竖直、限速限加速度", GREEN),
        ("易碎或玻璃/陶瓷材质", "FRAGILE_GENTLE 轻柔夹持（力需标定）", ORANGE),
        ("存在非目标物体", "AVOID_CONTACT 禁止接触并保留间距", PURPLE),
        ("潜在液体 + 电气障碍物", "LIQUID_ELECTRICAL 禁止穿越设备上方", RED),
        ("锐利物体 / 刀具", "SHARP_REVIEW 人工确认抓取区域", (60, 72, 88)),
        ("触碰电气设备", "ELECTRICAL_TOUCH 未定义规程时拒绝", (150, 80, 20)),
    ]
    y = 130
    for cond, rule, color in rows:
        box(d, [60, y, 470, y + 62], CARD, LINE, 10, 2)
        d.text((80, y + 31), cond, font=font(16), fill=INK, anchor="lm")
        arrow(d, (476, y + 31), (530, y + 31), color, 3)
        box(d, [536, y, W - 60, y + 62], (250, 251, 253), color, 10, 2)
        d.text((556, y + 31), rule, font=font(15, True), fill=color, anchor="lm")
        y += 74
    # 状态优先级
    y += 6
    text(d, (60, y), "状态判定优先级：", 16, INK, True)
    chip(d, 220, y - 6, 120, 36, "blocked", (253, 236, 234), (192, 52, 29), RED, 14)
    text(d, (352, y + 12), ">", 18, MUTED, True, "mm")
    chip(d, 372, y - 6, 200, 36, "needs_clarification", (253, 241, 227), (232, 148, 46), ORANGE, 14)
    text(d, (584, y + 12), ">", 18, MUTED, True, "mm")
    chip(d, 604, y - 6, 160, 36, "ready_for_review", (230, 244, 236), (46, 139, 87), GREEN, 14)
    img.save(OUT / "w4_constraints.png")


def fig_evaluation():
    img = Image.new("RGB", (1000, 560), BG)
    d = ImageDraw.Draw(img)
    text(d, (50, 30), "离线回归与规则消融", 30, INK, True)
    text(d, (50, 72), "15 条固定样例；数据来自 results/offline_summary.json", 15, MUTED)
    # 坐标
    x0, y0, x1, y1 = 100, 130, 940, 440
    d.line([(x0, y0), (x0, y1)], fill=LINE, width=2)
    d.line([(x0, y1), (x1, y1)], fill=LINE, width=2)
    for v in (0, 25, 50, 75, 100):
        yy = y1 - (y1 - y0) * v / 100
        d.line([(x0, yy), (x1, yy)], fill=(238, 241, 245), width=1)
        d.text((x0 - 12, yy), f"{v}%", font=font(13), fill=MUTED, anchor="rm")
    groups = [
        ("任务字段正确率", 100.0, 100.0),
        ("状态正确率", 73.3, 100.0),
        ("关键规则漏检率", 100.0, 0.0),
    ]
    gw = (x1 - x0) / 3
    bw = 46
    for gi, (name, off, on) in enumerate(groups):
        gx = x0 + gw * gi + gw / 2
        for bi, (val, color) in enumerate(((off, (170, 180, 195)), (on, BLUE))):
            bx = gx - bw - 6 if bi == 0 else gx + 6
            bh = (y1 - y0) * val / 100
            d.rectangle([bx, y1 - bh, bx + bw, y1], fill=color)
            d.text((bx + bw / 2, y1 - bh - 14), f"{val:.1f}%", font=font(13, True), fill=INK, anchor="mm")
        d.text((gx, y1 + 22), name, font=font(15, True), fill=INK, anchor="ma")
    # 图例
    d.rectangle([x0, 505, x0 + 18, 523], fill=(170, 180, 195))
    d.text((x0 + 26, 514), "关闭规则", font=font(14), fill=MUTED, anchor="lm")
    d.rectangle([x0 + 130, 505, x0 + 148, 523], fill=BLUE)
    d.text((x0 + 156, 514), "启用规则", font=font(14), fill=MUTED, anchor="lm")
    d.text((x0 + 260, 514), "状态正确率 73.3% → 100%；关键规则漏检率 100% → 0%", font=font(14), fill=INK, anchor="lm")
    img.save(OUT / "w5_evaluation.png")


def fig_photo():
    scene = json.loads((ROOT / "data" / "photos" / "scene_desk1.json").read_text(encoding="utf-8"))
    img = Image.open(ROOT / "data" / "photos" / "photo_desk1.jpg").convert("RGB")
    img.thumbnail((1000, 720))
    d = ImageDraw.Draw(img)
    w, h = img.size
    for o in scene["objects"]:
        x1, y1, x2, y2 = o["bbox"]
        box_ = [x1 * w, y1 * h, x2 * w, y2 * h]
        color = (76, 127, 224) if o["category"] != "plant" else (88, 194, 125)
        d.rectangle(box_, outline=color, width=5)
        label = f'{o["id"]} · {o["category"]}'
        tw = d.textlength(label, font=font(16, True)) + 14
        d.rectangle([box_[0], box_[1], box_[0] + tw, box_[1] + 26], fill=color)
        d.text((box_[0] + 7, box_[1] + 4), label, font=font(16, True), fill=(255, 255, 255))
    img.save(OUT / "w5_photo.png")


def count_tests():
    result = {}
    for p in (ROOT / "tests").glob("test_*.py"):
        result[p.stem] = len(re.findall(r"^\s*def test_", p.read_text(encoding="utf-8"), re.M))
    return result


def fig_tests():
    counts = count_tests()
    total = sum(counts.values())
    img = Image.new("RGB", (1000, 480), BG)
    d = ImageDraw.Draw(img)
    text(d, (50, 30), "自动化测试覆盖分布", 30, INK, True)
    text(d, (50, 72), f"共 {total} 项测试；核心逻辑、命令行、模型协议、可视化", 15, MUTED)
    x0, y0 = 60, 130
    names = {"test_core": "核心逻辑", "test_cli": "命令行入口", "test_provider": "模型协议", "test_visualize": "可视化"}
    colors = [BLUE, GREEN, ORANGE, PURPLE]
    mx = max(counts.values())
    for i, (key, label) in enumerate(names.items()):
        n = counts.get(key, 0)
        y = y0 + i * 70
        d.text((x0, y), f"{label}（{key}）", font=font(16), fill=INK, anchor="lm")
        bar_x = 330
        w = int((760 - bar_x) * n / mx)
        d.rectangle([bar_x, y - 16, bar_x + w, y + 16], fill=colors[i])
        d.text((bar_x + w + 10, y), f"{n} 项", font=font(15, True), fill=INK, anchor="lm")
    text(d, (60, 430), f"合计 {total} 项；运行：py -3.11 -m unittest discover -s tests -v", 14, MUTED)
    img.save(OUT / "w6_tests.png")


def fig_routes():
    img, d = canvas(600, "技术路线比选", "从三种可行方案中确定「模型提事实 + 规则定安全」的组合路线")
    cards = [
        ("A 传统视觉检测", BLUE, ["成熟、推理快", "可完全离线"], ["类别固定、需训练数据", "不理解自然语言指令"], "仅适合固定分拣"),
        ("B 端到端 VLM", ORANGE, ["语义理解强", "零样本泛化较好"], ["安全结论黑箱", "参数不可配置、不可审计"], "难对齐安全标准"),
        ("C VLM + 规则库", GREEN, ["模型只输出事实", "规则可审计、可修改", "未知项保守处理"], [], "选定路线"),
    ]
    w, gap = 340, 20
    for i, (title, color, pros, cons, conclusion) in enumerate(cards):
        x = 60 + i * (w + gap)
        box(d, [x, 120, x + w, 500], CARD, LINE, 14, 2)
        d.rectangle([x, 120, x + w, 176], fill=color)
        d.text((x + w / 2, 148), title, font=font(18, True), fill=(255, 255, 255), anchor="mm")
        yy = 198
        d.text((x + 16, yy), "优势", font=font(13, True), fill=MUTED)
        yy += 26
        for p in pros:
            d.text((x + 16, yy), "√ " + p, font=font(14), fill=GREEN)
            yy += 28
        yy += 10
        if cons:
            d.text((x + 16, yy), "风险", font=font(13, True), fill=MUTED)
            yy += 26
            for c in cons:
                d.text((x + 16, yy), "× " + c, font=font(14), fill=RED)
                yy += 28
        d.text((x + 16, 452), "结论：" + conclusion, font=font(14, True), fill=color)
    text(d, (60, 560), "取舍：安全必须可解释、可配置，因此不用端到端模型直接给安全结论。", 14, MUTED)
    img.save(OUT / "w1_routes.png")


def fig_parse_flow():
    img, d = canvas(620, "指令解析决策流程", "先拒绝否定与多步骤，再按动词分流；均不匹配则要求改写")
    box(d, [340, 118, 860, 172], (232, 240, 255), (200, 212, 236), 10, 1)
    d.text((600, 145), "输入：一条中文单步指令", font=font(17, True), fill=BLUE, anchor="mm")
    rows = [
        ("① 含否定 / 多步骤？", "是", "unknown（要求拆分为单一操作）", RED),
        ("② 是放置类动词？", "是", "place（切分目标 / 目的地 / 方向）", GREEN),
        ("③ 是抓取类动词？", "是", "pick", GREEN),
        ("④ 是触碰类动词？", "是", "touch", GREEN),
    ]
    y = 200
    for label, yes, result, color in rows:
        box(d, [100, y, 620, y + 56], CARD, LINE, 10, 2)
        d.text((120, y + 28), label, font=font(16), fill=INK, anchor="lm")
        box(d, [660, y, 1120, y + 56], (250, 251, 253), color, 10, 2)
        d.text((680, y + 28), result, font=font(15, True), fill=color, anchor="lm")
        arrow(d, (622, y + 28), (656, y + 28), color, 3)
        d.text((640, y + 12), "是", font=font(12), fill=MUTED, anchor="mm")
        if y + 56 < 540:
            arrow(d, (360, y + 56), (360, y + 74), MUTED, 2)
            d.text((372, y + 66), "否", font=font(12), fill=MUTED, anchor="lm")
        y += 74
    box(d, [100, y, 620, y + 56], (253, 236, 234), (192, 52, 29), 10, 2)
    d.text((120, y + 28), "均不匹配 → unknown", font=font(16, True), fill=RED, anchor="lm")
    img.save(OUT / "w3_flow.png")


def fig_experiment_pipeline():
    img, d = canvas(420, "实验流水线", "照片采集 → 人工标注 → 运行程序 → 结果比对 → 指标计算")
    steps = [("① 照片采集", "自由许可 / 实拍"), ("② 人工标注", "属性 + 包围框"),
             ("③ 运行程序", "离线或在线"), ("④ 结果比对", "逐字段核对"), ("⑤ 指标计算", "正确率 / 漏检率")]
    xs = [120 + i * 240 for i in range(5)]
    for i, (title, sub) in enumerate(steps):
        x = xs[i]
        box(d, [x - 95, 170, x + 95, 270], CARD, LINE, 12, 2)
        d.text((x, 202), title, font=font(16, True), fill=INK, anchor="mm")
        d.text((x, 236), sub, font=font(13), fill=MUTED, anchor="mm")
        if i < 4:
            arrow(d, (x + 97, 220), (x + 143, 220), BLUE, 3)
    text(d, (60, 130), "控制变量：固定模型版本、提示词、相机条件与规则版本", 14, MUTED)
    text(d, (60, 330), "标注规范：先独立标注再看程序输出；不确定属性标 unknown；失败样例单独计入失败率", 14, MUTED)
    img.save(OUT / "w5_pipeline.png")


def fig_deliverables():
    img, d = canvas(520, "交付物结构", "程序、测试集、报告、视频四件套，统一服务于后续运动规划")
    cards = [
        ("可运行程序", BLUE, ["main.py 命令行", "safety/ 核心包", "标准库零依赖"]),
        ("典型场景测试集", GREEN, ["3 个预置场景", "15 条回归样例", "3 张真实照片"]),
        ("实验分析报告", ORANGE, ["离线回归与消融", "逐样例行为", "失效边界分析"]),
        ("演示视频", PURPLE, ["6 个镜头", "31 秒 1280×720", "脚本自动生成"]),
    ]
    w, gap = 250, 20
    for i, (title, color, items) in enumerate(cards):
        x = 60 + i * (w + gap)
        box(d, [x, 130, x + w, 400], CARD, LINE, 14, 2)
        d.rectangle([x, 130, x + w, 182], fill=color)
        d.text((x + w / 2, 156), title, font=font(17, True), fill=(255, 255, 255), anchor="mm")
        yy = 210
        for it in items:
            d.ellipse([x + 18, yy + 5, x + 26, yy + 13], fill=color)
            d.text((x + 34, yy), it, font=font(14), fill=INK)
            yy += 38
    d.text((60, 450), "四件套齐备后，任务与约束可交给深度定位、抓取位姿与运动规划模块。", font=font(15), fill=INK)
    img.save(OUT / "w6_deliverables.png")


def fig_concepts():
    img, d = canvas(520, "核心概念关系", "场景与指令是输入；规则库把属性翻译成约束；约束决定状态与输出")
    items = [
        ("场景", "物体 + 颜色/材质\n+ 风险属性", BLUE),
        ("任务", "动作 / 目标 /\n目的地 / 方向", GREEN),
        ("规则", "7 条安全规则\n含参数与严重度", ORANGE),
        ("约束", "可执行参数\n+ 证据 + 来源", PURPLE),
        ("状态", "阻止 / 澄清 /\n待审核", RED),
        ("输出", "JSON / Markdown\n/ HTML", (60, 72, 88)),
    ]
    w, gap = 165, 20
    for i, (title, desc, color) in enumerate(items):
        x = 50 + i * (w + gap)
        box(d, [x, 160, x + w, 360], CARD, color, 12, 2)
        d.rectangle([x, 160, x + w, 208], fill=color)
        d.text((x + w / 2, 184), title, font=font(18, True), fill=(255, 255, 255), anchor="mm")
        d.multiline_text((x + w / 2, 250), desc, font=font(13), fill=INK, anchor="ma", align="center", spacing=8)
        if i < len(items) - 1:
            arrow(d, (x + w + 2, 260), (x + w + gap - 2, 260), BLUE, 3)
    text(d, (50, 420), "一句话：模型负责“看清楚”，规则负责“判安全”，程序负责“讲清楚”。", 15, INK)
    img.save(OUT / "w1_concepts.png")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    fig_architecture()
    fig_roadmap()
    fig_routes()
    fig_concepts()
    fig_matrix()
    fig_parse()
    fig_parse_flow()
    fig_constraints()
    fig_evaluation()
    fig_photo()
    fig_experiment_pipeline()
    fig_tests()
    fig_deliverables()
    print("已生成：")
    for p in sorted(OUT.glob("*.png")):
        print(f"  {p.relative_to(ROOT)}  ({p.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
