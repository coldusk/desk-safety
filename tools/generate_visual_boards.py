"""生成两张高清晰度答辩视觉展板（深色科技风）：
1. results/unified_showcase/real_to_sim_showcase.png
   Real-to-Sim 真实工位实拍 -> 3D 物理安全仿真 2x3 对照展板
2. results/unified_showcase/four_defenses_board.png
   四大极端安全防线（模糊澄清 / 突发遮挡 / U 形死胡同 / 双臂破局）2x2 展板
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "results" / "unified_showcase"


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
    ]
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _fit_cover(img_path: Path, size: tuple[int, int]) -> Image.Image:
    im = Image.open(img_path).convert("RGB")
    return ImageOps.fit(im, size, method=Image.Resampling.LANCZOS)


def _fit_contain(img_path: Path, size: tuple[int, int], bg: tuple[int, int, int] = (255, 255, 255)) -> Image.Image:
    im = Image.open(img_path).convert("RGB")
    return ImageOps.pad(im, size, method=Image.Resampling.LANCZOS, color=bg)


def build_real_to_sim_board() -> Path:
    W, H = 1800, 1040
    canvas = Image.new("RGB", (W, H), (8, 14, 28))
    draw = ImageDraw.Draw(canvas)

    f_title = _load_font(34, bold=True)
    f_sub = _load_font(19)
    f_card = _load_font(20, bold=True)
    f_cap = _load_font(16)
    f_badge = _load_font(16, bold=True)

    draw.text((48, 28), "Real-to-Sim 真实工位实拍  →  3D 物理安全仿真全链路映射", fill=(241, 245, 249), font=f_title)
    draw.text((48, 74), "从真实桌面高危痛点出发：VLM 100% 协议通过 + 17 条规则定性 + 3D 多范式物理验证（单臂 / 7-DOF Panda / 双臂）", fill=(148, 163, 184), font=f_sub)

    cols = [
        (
            "场景 A · 含液水杯 + 笔记本电脑",
            ROOT / "data" / "photos" / "photo_desk1.jpg",
            "实拍 1：桌面水杯紧邻笔记本，直行极易泼溅短路",
            ROOT / "results" / "sim" / "poster_s1_cross_dual.png",
            "双臂 CRoSS-Dual：副臂移走电脑，主臂 0 违规提速 51.6%",
            (56, 189, 248),
        ),
        (
            "场景 B · 带盖水杯（液体状态未知）",
            ROOT / "data" / "photos" / "photo_desk3.jpg",
            "实拍 2：不透明带盖杯无法目测液面，触发保守澄清",
            ROOT / "results" / "unified_showcase" / "panda_demo" / "camera.png",
            "Franka Panda 7-DOF：双 RGB-D 1.9 mm 定位 + 确认后绕行",
            (52, 211, 153),
        ),
        (
            "场景 C · 满液水杯 + 通电插线板与纸箱",
            ROOT / "data" / "photos" / "photo_desk4.jpg",
            "实拍 3：4K 高清工位图，预处理 3× 提速且 100% 识别插线板",
            ROOT / "results" / "sim" / "poster_s2_power_strip.png",
            "Box-SDF 动力学 CBF：92% 满液限速绕避插线板红框与纸箱",
            (251, 191, 36),
        ),
    ]

    card_w = 540
    img_w, img_h = 504, 300
    gap = 42
    x0 = 48

    for idx, (col_title, real_p, real_cap, sim_p, sim_cap, accent) in enumerate(cols):
        cx = x0 + idx * (card_w + gap)
        # 列头条
        draw.rounded_rectangle([cx, 118, cx + card_w, 158], radius=10, fill=(18, 30, 52), outline=accent, width=2)
        draw.text((cx + 16, 126), col_title, fill=accent, font=f_card)

        # 上卡片：实拍
        y_top = 172
        draw.rounded_rectangle([cx, y_top, cx + card_w, y_top + 372], radius=14, fill=(15, 23, 42), outline=(51, 65, 85), width=2)
        im_real = _fit_cover(real_p, (img_w, img_h))
        canvas.paste(im_real, (cx + 18, y_top + 16))
        draw.rounded_rectangle([cx + 28, y_top + 26, cx + 150, y_top + 58], radius=8, fill=(15, 23, 42))
        draw.text((cx + 38, y_top + 31), "REAL 实拍", fill=(248, 250, 252), font=f_badge)
        draw.text((cx + 18, y_top + 332), real_cap, fill=(203, 213, 225), font=f_cap)

        # 向下箭头
        ax = cx + card_w // 2
        draw.polygon([(ax - 12, y_top + 384), (ax + 12, y_top + 384), (ax, y_top + 406)], fill=accent)

        # 下卡片：3D 仿真
        y_bot = y_top + 416
        draw.rounded_rectangle([cx, y_bot, cx + card_w, y_bot + 386], radius=14, fill=(15, 23, 42), outline=accent, width=2)
        im_sim = _fit_cover(sim_p, (img_w, img_h))
        canvas.paste(im_sim, (cx + 18, y_bot + 16))
        draw.rounded_rectangle([cx + 28, y_bot + 26, cx + 178, y_bot + 58], radius=8, fill=(6, 78, 59))
        draw.text((cx + 38, y_bot + 31), "SIM 3D 闭环", fill=(167, 243, 208), font=f_badge)
        draw.text((cx + 18, y_bot + 332), sim_cap, fill=(241, 245, 249), font=f_cap)

    out = OUT_DIR / "real_to_sim_showcase.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, quality=95)
    return out


def build_four_defenses_board() -> Path:
    W, H = 1800, 1080
    canvas = Image.new("RGB", (W, H), (8, 14, 28))
    draw = ImageDraw.Draw(canvas)

    f_title = _load_font(34, bold=True)
    f_sub = _load_font(19)
    f_card = _load_font(22, bold=True)
    f_cap = _load_font(17)

    draw.text((48, 28), "Desk-Safety 四大极端安全防线（故障对抗与自主恢复实测）", fill=(241, 245, 249), font=f_title)
    draw.text((48, 74), "直面真实具身操作四大高危失效模式：感知模糊 · 视角遮挡 · 局部极小死锁 · 通道阻塞", fill=(148, 163, 184), font=f_sub)

    items = [
        (
            "防线 1 · 感知不确定 → 失效安全人工澄清",
            "带盖水杯无法判别液面时禁止盲目运动，人工确认后 <5 ms 重算，双 RGB-D 定位误差仅 1.9 mm",
            ROOT / "results" / "unified_showcase" / "panda_demo" / "depth.png",
            (56, 189, 248),
            False,
        ),
        (
            "防线 2 · 突发相机遮挡 → CRoSS 账本橙色悬停",
            "遮挡或丢跟踪期间拒绝解除原禁飞保护，机械臂强制悬停，仅同身份复测确认后原子提交恢复",
            ROOT / "results" / "sim" / "poster_s3_occlusion_hold.png",
            (251, 191, 36),
            False,
        ),
        (
            "防线 3 · U 形死胡同陷阱 → CFMs 100/100 脱困",
            "传统短视 HOCBF 100% 腔内截停，CFMs（ICF+CCF）凭借多步累积自由度实现 100/100 安全绕行到达",
            ROOT / "results" / "sim" / "cfm_u_trap_comparison.png",
            (167, 139, 250),
            True,
        ),
        (
            "防线 4 · 禁飞通道阻塞 → CRoSS-Dual 双臂移障 + RAX 封存",
            "副臂先移走笔记本并经账本核实清空，主臂提速 51.6%（0.000 mm 误差），Mini-Safe-RAX 95% 自动封存",
            ROOT / "results" / "unified_showcase" / "mini_safe_rax_curve.png",
            (52, 211, 153),
            True,
        ),
    ]

    cw, ch = 836, 445
    iw, ih = 796, 326
    positions = [(48, 124), (916, 124), (48, 598), (916, 598)]

    for (title, desc, img_p, accent, use_contain), (cx, cy) in zip(items, positions):
        draw.rounded_rectangle([cx, cy, cx + cw, cy + ch], radius=16, fill=(15, 23, 42), outline=accent, width=2)
        draw.text((cx + 20, cy + 14), title, fill=accent, font=f_card)
        draw.text((cx + 20, cy + 48), desc, fill=(203, 213, 225), font=f_cap)
        im = _fit_contain(img_p, (iw, ih)) if use_contain else _fit_cover(img_p, (iw, ih))
        canvas.paste(im, (cx + 20, cy + 92))

    out = OUT_DIR / "four_defenses_board.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out, quality=95)
    return out


if __name__ == "__main__":
    p1 = build_real_to_sim_board()
    p2 = build_four_defenses_board()
    print(f"Generated: {p1} ({p1.stat().st_size/1024:.1f} KB)")
    print(f"Generated: {p2} ({p2.stat().st_size/1024:.1f} KB)")
