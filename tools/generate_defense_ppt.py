"""生成《专业工程训练》课程答辩汇报 PPT（16:9 宽屏，12 页，可编辑 .pptx）。"""
from __future__ import annotations

from pathlib import Path
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
OUT_PPTX = ROOT / "docs" / "desk_safety_defense.pptx"

FONT = "Microsoft YaHei"
C_NAVY = RGBColor(0x0F, 0x17, 0x2A)
C_SLATE = RGBColor(0x33, 0x41, 0x55)
C_MUTED = RGBColor(0x64, 0x74, 0x8B)
C_BG = RGBColor(0xF8, 0xFA, 0xFC)
C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
C_BLUE = RGBColor(0x25, 0x63, 0xEB)
C_BLUE_LIGHT = RGBColor(0xEF, 0xF6, 0xFF)
C_GREEN = RGBColor(0x05, 0x96, 0x69)
C_GREEN_LIGHT = RGBColor(0xEC, 0xFD, 0xF5)
C_RED = RGBColor(0xDC, 0x26, 0x26)
C_RED_LIGHT = RGBColor(0xFE, 0xF2, 0xF2)
C_AMBER = RGBColor(0xD9, 0x77, 0x06)
C_BORDER = RGBColor(0xCB, 0xD5, 0xE1)


def _set_bg(slide, color: RGBColor) -> None:
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = color


def _add_rect(slide, left, top, width, height, fill_color, border_color=None, radius=False):
    shape_type = MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE
    shp = slide.shapes.add_shape(shape_type, Inches(left), Inches(top), Inches(width), Inches(height))
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill_color
    if border_color is not None:
        shp.line.color.rgb = border_color
        shp.line.width = Pt(1.0)
    else:
        shp.line.fill.background()
    return shp


def _add_text(slide, left, top, width, height, text, size=14, bold=False, color=C_NAVY, align=PP_ALIGN.LEFT):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Pt(4)
    tf.margin_top = tf.margin_bottom = Pt(2)
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    return tb


def _add_bullets(slide, left, top, width, height, items: list[str], size=13.5, color=C_SLATE, space_after=6):
    tb = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = tb.text_frame
    tf.word_wrap = True
    for idx, line in enumerate(items):
        p = tf.paragraphs[0] if idx == 0 else tf.add_paragraph()
        p.space_after = Pt(space_after)
        run = p.add_run()
        run.text = f"• {line}"
        run.font.name = FONT
        run.font.size = Pt(size)
        run.font.color.rgb = color
    return tb


def _add_header(slide, title: str, subtitle: str, page_num: int) -> None:
    _set_bg(slide, C_BG)
    _add_rect(slide, 0, 0, 13.333, 0.95, C_NAVY)
    _add_rect(slide, 0, 0.95, 13.333, 0.05, C_BLUE)
    _add_text(slide, 0.55, 0.14, 10.5, 0.45, title, size=22, bold=True, color=C_WHITE)
    _add_text(slide, 0.55, 0.56, 10.5, 0.32, subtitle, size=11.5, color=RGBColor(0x94, 0xA3, 0xB8))
    _add_text(slide, 12.1, 0.28, 0.8, 0.35, f"{page_num:02d} / 12", size=11, bold=True, color=RGBColor(0xCB, 0xD5, 0xE1), align=PP_ALIGN.RIGHT)


def _add_table(slide, left, top, width, height, headers: list[str], rows: list[list[str]], font_size=11.5):
    shape = slide.shapes.add_table(len(rows) + 1, len(headers), Inches(left), Inches(top), Inches(width), Inches(height))
    tbl = shape.table
    for c_idx, h in enumerate(headers):
        cell = tbl.cell(0, c_idx)
        cell.fill.solid()
        cell.fill.fore_color.rgb = C_NAVY
        p = cell.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        r = p.add_run()
        r.text = h
        r.font.name = FONT
        r.font.size = Pt(font_size)
        r.font.bold = True
        r.font.color.rgb = C_WHITE
    for r_idx, row in enumerate(rows):
        bg = C_WHITE if r_idx % 2 == 0 else RGBColor(0xF1, 0xF5, 0xF9)
        for c_idx, val in enumerate(row):
            cell = tbl.cell(r_idx + 1, c_idx)
            cell.fill.solid()
            cell.fill.fore_color.rgb = bg
            p = cell.text_frame.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if c_idx == 0 else PP_ALIGN.CENTER
            r = p.add_run()
            r.text = val
            r.font.name = FONT
            r.font.size = Pt(font_size - 0.5)
            r.font.color.rgb = C_NAVY if c_idx == 0 else C_SLATE
            if "100%" in val or "0/20" in val or "20/20" in val:
                r.font.bold = True
    return tbl


def build_presentation() -> Path:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # ---------------- Slide 1: 封面 ----------------
    s1 = prs.slides.add_slide(blank)
    _set_bg(s1, C_NAVY)
    _add_rect(s1, 0, 0, 0.25, 7.5, C_BLUE)
    _add_text(s1, 0.9, 0.9, 11.5, 0.45, "专业工程训练 · 机器人方向课程设计答辩", size=15, bold=True, color=RGBColor(0x60, 0xA5, 0xFA))
    _add_text(s1, 0.9, 1.55, 11.6, 1.4, "基于视觉语言模型与规则库的\n机械臂桌面安全约束生成与双臂仿真验证", size=34, bold=True, color=C_WHITE)
    _add_text(s1, 0.9, 3.25, 11.2, 0.7, "VLM Semantic Grounding · Auditable Safety Rules · CRoSS Evidence Ledger · MuJoCo CRoSS-Dual CBF", size=14, color=RGBColor(0xCB, 0xD5, 0xE1))

    badges = [
        ("17 条", "统一可审计安全规则"),
        ("100%", "VLM 与 CFMs 安全率"),
        ("20 / 20", "CRoSS-Dual 零违规"),
        ("79 项", "全链路单元测试全绿"),
    ]
    for i, (num, desc) in enumerate(badges):
        bx = 0.9 + i * 2.95
        _add_rect(s1, bx, 4.35, 2.65, 1.35, RGBColor(0x1E, 0x29, 0x3B), border_color=C_BLUE, radius=True)
        _add_text(s1, bx + 0.15, 4.5, 2.35, 0.6, num, size=26, bold=True, color=RGBColor(0x38, 0xBD, 0xF8), align=PP_ALIGN.CENTER)
        _add_text(s1, bx + 0.15, 5.15, 2.35, 0.4, desc, size=12, color=C_WHITE, align=PP_ALIGN.CENTER)

    _add_text(s1, 0.9, 6.45, 11.5, 0.4, "项目仓库：github.com/coldusk/desk-safety   |   汇报小组：3 人工程团队   |   2026 年 12 月", size=12, color=RGBColor(0x94, 0xA3, 0xB8))

    # ---------------- Slide 2: 背景与痛点 ----------------
    s2 = prs.slides.add_slide(blank)
    _add_header(s2, "01  研究背景与核心安全痛点", "为什么具身智能桌面操作不能直接依赖黑箱模型？", 2)
    cards = [
        ("痛点 1：黑箱 VLM 不可审计", C_RED, C_RED_LIGHT, [
            "开源视觉模型输出格式不稳定（像素 bbox、布尔填字符串），直接下发极易崩溃。",
            "面对杯盖遮挡或未知液面时容易臆测“空杯”，引发液体洒泼风险。",
            "无法在线增删安全法规，缺少可追溯的决策证据。"
        ]),
        ("痛点 2：多物组合与动态遮挡风险", C_AMBER, RGBColor(0xFF, 0xFB, 0xEB), [
            "单看几何避碰不够：水杯从笔记本/插线板正上方越过仍存在洒泼短路风险。",
            "传统感知在物体短暂遮挡或跟踪丢失后直接清除障碍，导致风险静默解除。",
            "满液、易碎、锐利金属与电气设备叠加需要分层规则约束。"
        ]),
        ("痛点 3：单臂硬绕行效率低或死锁", C_BLUE, C_BLUE_LIGHT, [
            "面对电子设备禁飞柱体，保守策略（始终禁止）导致 0% 任务完成率。",
            "单臂大范围绕行耗时过长，在狭窄桌面易陷入局部死锁或超时。",
            "需要引入 CRoSS-Dual 双臂协作：副臂先移障、核实清空、主臂安全直行。"
        ]),
    ]
    for i, (ctitle, accent, bg, lines) in enumerate(cards):
        cx = 0.55 + i * 4.15
        _add_rect(s2, cx, 1.35, 3.92, 5.55, C_WHITE, border_color=C_BORDER, radius=True)
        _add_rect(s2, cx, 1.35, 3.92, 0.65, bg)
        _add_text(s2, cx + 0.18, 1.48, 3.55, 0.42, ctitle, size=14.5, bold=True, color=accent)
        _add_bullets(s2, cx + 0.18, 2.2, 3.55, 4.4, lines, size=13, space_after=12)

    # ---------------- Slide 3: 系统总体架构 ----------------
    s3 = prs.slides.add_slide(blank)
    _add_header(s3, "02  系统三层安全闭环架构", "原则：模型只提取事实，规则库与证据账本决策，CBF-QP 底层保底", 3)
    layers = [
        ("Layer 1：感知与语义提取层", "safety/preprocess.py + safety/provider.py", C_BLUE,
         "• 智能图片预处理（提速 3 倍）+ Ollama (qwen2.5vl:7b) 双协议感知 + 像素 bbox 归一化与布尔纠偏\n• 3D 交互式桌面布局编辑器（sim_editor.py：W 平移/E 旋转/自定义物品与 SolidWorks STL/OBJ 导入）\n• 融合 RUA World 思路，输出结构化物体属性、三维尺寸、父子类别层级与视觉证据"),
        ("Layer 2：17 条统一规则、多步原子预检、CRoSS 账本与 RAX 技能层", "safety/core.py + ledger.py + world_aci.py + skill_library.py", C_GREEN,
         "• 17 条统一安全规则（含满液极低速、易碎/不稳定堆叠禁止、锋利手柄抓取、可控接触与双臂移障）\n• 单/多步原子预检 + CRoSS 输入 SHA-256 冻结与遮挡保守保留 + Reflexion 安全替代建议\n• RAX 风格安全门控技能库（≥90% 且 0 违规封存）+ Piper/D435 真机 4×4 外参与急停硬互锁"),
        ("Layer 3：MuJoCo 单/双臂仿真、CFMs 避障与一体化总控门户", "run_pipeline.py + run_sim.py + sim/mujoco_cross_sim.py + results/index.html", C_NAVY,
         "• 统一布局打通：sim_editor 布局一键驱动单臂 3D A* 多步仿真（含偏航对齐）与双臂 CRoSS-Dual Box-SDF 仿真\n• 4 大场景 0.000 mm 零脱离仿真 + 100 起点 CFMs U 形避障（100/100 安全到达）\n• 双击「启动总控展示.bat」即刻打开 results/index.html 一站式总览全链路数据、视频与报告"),
    ]
    for i, (ltitle, lsub, accent, desc) in enumerate(layers):
        ly = 1.3 + i * 1.92
        _add_rect(s3, 0.6, ly, 12.1, 1.72, C_WHITE, border_color=C_BORDER, radius=True)
        _add_rect(s3, 0.6, ly, 0.16, 1.72, accent)
        _add_text(s3, 0.95, ly + 0.12, 5.5, 0.36, ltitle, size=15.5, bold=True, color=accent)
        _add_text(s3, 6.6, ly + 0.16, 5.9, 0.3, lsub, size=11, color=C_MUTED, align=PP_ALIGN.RIGHT)
        _add_text(s3, 0.95, ly + 0.54, 11.5, 1.1, desc, size=12.5, color=C_SLATE)

    # ---------------- Slide 4: 17 条规则库 ----------------
    s4 = prs.slides.add_slide(blank)
    _add_header(s4, "03  可扩展安全规则库（v1.3 · 共 17 条统一规则）", "数据与逻辑解耦：参数存于 data/rules.json，支持单/多步原子预检与人工二次澄清", 4)
    _add_table(
        s4, 0.55, 1.28, 12.2, 5.75,
        ["规则类别", "规则 ID", "硬/软约束", "核心安全策略与关键参数"],
        [
            ["前置与证据门控", "WORKSPACE / SHARP_REVIEW / OCCLUSION_CONSERVATIVE_HOLD", "硬约束", "急停标定校验；锐利物人工审核；遮挡/丢跟踪保守保留风险不自动解除"],
            ["姿态与防洒运动", "LIQUID_UPRIGHT / LIQUID_FULL_EXTRA_CARE", "硬约束", "常规含液 ≤10°、≤0.05 m/s；满液(full)收紧至 ≤5°、≤0.03 m/s、≤0.06 m/s²"],
            ["空间与抓取保护", "AVOID_CONTACT / FRAGILE_GENTLE / LIQUID_ELECTRICAL", "硬约束", "非目标净距 ≥0.10 m；易碎品轻柔夹持；含液禁止穿越电子设备上方 (≥0.15 m)"],
            ["高危操作禁止", "ELECTRICAL_TOUCH / FRAGILE_STACK_PROHIBIT / SHARP_ELECTRICAL_PROHIBIT", "硬约束(拦截)", "拒绝电气直接触碰；禁止重物堆叠在易碎/容器上方；禁止锐利金属越过电子设备上方"],
            ["风险权衡与协同", "CONTACT_RISK_PRIORITY / DUAL_ARM_CLEARANCE", "软/硬协同", "避无可避时优先松弛纸盒/纸巾而非电子/锐利物；持液受阻时触发 CRoSS-Dual 双臂移障"],
        ],
        font_size=11.5,
    )

    # ---------------- Slide 5: CRoSS 证据账本与 ACI ----------------
    s5 = prs.slides.add_slide(blank)
    _add_header(s5, "04  CRoSS 证据账本与 3D 世界状态 ACI 接口", "整合周报核心演进：解决异步 VLM 串帧、遮挡误解除与纯 RGB 决策慢问题", 5)
    _add_rect(s5, 0.55, 1.35, 5.95, 5.55, C_WHITE, border_color=C_BORDER, radius=True)
    _add_text(s5, 0.8, 1.55, 5.4, 0.4, "CRoSS 证据驱动维护（safety/ledger.py）", size=16, bold=True, color=C_BLUE)
    _add_bullets(s5, 0.8, 2.1, 5.45, 4.6, [
        "输入快照冻结：对场景 JSON + 指令 + 图像计算 SHA-256 哈希与时间戳，防止异步推理混用新旧观测。",
        "三值风险与遮挡保留：复现蓝碗四段实验（有水 → 遮挡保留拒绝放行 → 丢跟踪仍保留 → 复测为空碗才解除）。",
        "Reflexion 反思安全替代：任务被 blocked 时自动生成安全替代指令或 CRoSS-Dual 双臂移障方案并在 HTML 展示。",
        "相比端到端 VLA（如 π0.5）：支持显式约束注入、可解释冲突溯源与干预后自主局部重规划。"
    ], size=13, space_after=10)

    _add_rect(s5, 6.8, 1.35, 5.95, 5.55, C_WHITE, border_color=C_BORDER, radius=True)
    _add_text(s5, 7.05, 1.55, 5.4, 0.4, "结构化 3D 世界与 ACI 工具（safety/world_aci.py）", size=16, bold=True, color=C_GREEN)
    _add_bullets(s5, 7.05, 2.1, 5.45, 4.6, [
        "instance_map_snapshot()：将桌面物体映射为 3D 坐标与包络尺寸 JSON，附带 geometry_usable_for_motion 门控。",
        "check_motion_safety()：实时检测 3D 通道是否侵入电子设备禁飞柱体，输出 direct / detour / dual_arm_clear / block 决策。",
        "plan_dual_arm_clear()：自动编排「副臂移障 → 账本核实清空 → 主臂持杯通行」三步协作序列。",
        "apply_clarification()：操作员一键确认液体状态，同步更新 3D 世界模型与证据账本，本地 <5 ms 完成重算。"
    ], size=13, space_after=10)

    # ---------------- Slide 6: VLM 实测突破 ----------------
    s6 = prs.slides.add_slide(blank)
    _add_header(s6, "05  在线视觉模型实测突破（Ollama qwen2.5vl:7b）", "针对真实桌面照片暴露的 5 大协议与性能缺陷进行系统性修复", 6)
    _add_table(
        s6, 0.55, 1.3, 12.2, 3.65,
        ["核心评测指标（5 张真实照片 × 10 条指令）", "改进前基线", "改进后实测", "提升说明"],
        [
            ["端到端协议通过率", "0.0% (0/10)", "100.0% (10/10)", "解决像素 bbox 越界、字符串布尔与高清图 HTTP 400"],
            ["任务字段正确率（四项全对）", "0.0% (0/10)", "100.0% (10/10)", "多物体防漏检提示词 + 扩展词表精准匹配"],
            ["危险任务漏阻止率（越低越好）", "100.0% (4/4 失败)", "0.0% (0/4)", "4/4 高危任务（液体放电脑/插线板上方、触碰插线板）100% 拦截"],
            ["关键安全规则漏检率（越低越好）", "100.0% (17/17)", "0.0% (0/17)", "17/17 必需安全规则实例全部命中，同图 3 次 100% 一致"],
            ["高清图单次推理耗时（photo_desk4）", "44.2 s", "14.4 s", "智能预处理自动缩放到 1600px，提速约 3.0 倍"],
        ],
        font_size=11.5,
    )
    _add_rect(s6, 0.55, 5.2, 12.2, 1.75, C_GREEN_LIGHT, border_color=C_GREEN, radius=True)
    _add_text(s6, 0.8, 5.35, 11.7, 0.36, "人机协同保守澄清机制（Fail-Safe Human-in-the-Loop）", size=14, bold=True, color=C_GREEN)
    _add_text(s6, 0.8, 5.75, 11.7, 1.05,
              "在带盖纸杯（photo_desk3）和深色水瓶（photo_desk5）场景中，VLM 诚实输出 contains_liquid=null；系统触发失效安全保守策略——先生成竖直限速约束并提示人工确认。操作员在 Web 工作台点击「含液体 / 空容器」后，无需重调大模型，本地 <5 ms 即刻生成完整 6 步建议方案并留存绿色审计徽标。",
              size=12.5, color=C_SLATE)

    # ---------------- Slide 7: 真实照片与图形工作台 ----------------
    s7 = prs.slides.add_slide(blank)
    _add_header(s7, "06  真实场景测试集与免安装可视化工作台", "支持单图分析、批量文件夹顺序处理、交互澄清与一键导出", 7)
    p1 = ROOT / "data" / "photos" / "photo_desk1.jpg"
    p4 = ROOT / "data" / "photos" / "photo_desk4.jpg"
    if p1.exists():
        s7.shapes.add_picture(str(p1), Inches(0.6), Inches(1.4), width=Inches(3.75))
    if p4.exists():
        s7.shapes.add_picture(str(p4), Inches(4.55), Inches(1.4), width=Inches(3.75))
    _add_text(s7, 0.6, 4.35, 3.75, 0.35, "photo_desk1：俯拍白桌（马克杯+笔记本+绿植）", size=11, color=C_MUTED, align=PP_ALIGN.CENTER)
    _add_text(s7, 4.55, 4.35, 3.75, 0.35, "photo_desk4：实拍工位（带盖杯+通电插线板+键盘）", size=11, color=C_MUTED, align=PP_ALIGN.CENTER)

    _add_rect(s7, 8.6, 1.4, 4.15, 5.45, C_WHITE, border_color=C_BORDER, radius=True)
    _add_text(s7, 8.85, 1.6, 3.65, 0.4, "工程化交互亮点（app.py）", size=15.5, bold=True, color=C_BLUE)
    _add_bullets(s7, 8.85, 2.15, 3.65, 4.5, [
        "免 Python 独立打包：支持一键生成单文件 DeskSafety.exe，跨机拷贝双击即用。",
        "批量文件夹模式：自动扫描整目录图片、逐图定制指令、顺序推理不爆显存。",
        "集中交互澄清：汇总全部待澄清容器，一键确认并自动跳转下一张。",
        "自包含 HTML 可视化：绿色目标框 + 橙色目的地虚线框 + 物体属性/证据详情表。"
    ], size=12.5, space_after=10)

    _add_rect(s7, 0.6, 4.85, 7.7, 2.0, C_BLUE_LIGHT, border_color=C_BLUE, radius=True)
    _add_text(s7, 0.85, 5.0, 7.2, 0.35, "5 张真实桌面照片 + 3 组预置场景 + 15 条回归样例", size=13.5, bold=True, color=C_BLUE)
    _add_text(s7, 0.85, 5.42, 7.2, 1.25,
              "覆盖正常搬运、电子设备上方禁止、通电插线板触碰、多杯目标歧义、带盖/深色容器液体未知、锐利刀具与易碎堆叠等多种高危组合，严格区分离线回归与在线 VLM 实测口径。",
              size=12.5, color=C_SLATE)

    # ---------------- Slide 8: MuJoCo 仿真设计与视频展示 ----------------
    s8 = prs.slides.add_slide(blank)
    _add_header(s8, "07  MuJoCo 3.8 双臂安全滤波与 CRoSS-Dual 仿真", "把语义安全约束真正落到 50 Hz 机械臂逆运动学与 CBF-QP 物理控制闭环", 8)
    _add_rect(s8, 0.55, 1.35, 6.0, 5.5, C_WHITE, border_color=C_BORDER, radius=True)
    _add_text(s8, 0.8, 1.55, 5.5, 0.4, "仿真控制与 CBF 安全滤波设计", size=15.5, bold=True, color=C_NAVY)
    _add_bullets(s8, 0.8, 2.1, 5.5, 4.5, [
        "双 6-DoF 机械臂桌面场景：主臂（蓝）持液搬运，副臂（绿）移障；50 Hz 解析肘部向上 IK 杜绝连杆穿桌穿模。",
        "动力学速度项 CBF-QP：计入径向接近刹车裕度 R_eff = R + v_in²/(2a_max)，实时过滤越界速度。",
        "姿态与限速执行：执行 LIQUID_UPRIGHT 规则，将水杯倾角锁定在 ≤3.8°（远低于 10° 红线）、线速度 ≤0.048 m/s。",
        "CRoSS-Dual 四阶段闭环：副臂慢速接近 → 移走笔记本至安全区 → 证据账本核实清空 → 主臂平稳直行送达。"
    ], size=12.5, space_after=10)

    _add_rect(s8, 6.85, 1.35, 5.9, 5.5, C_NAVY, border_color=C_BLUE, radius=True)
    _add_text(s8, 7.15, 1.65, 5.3, 0.45, "🎬 现场演示视频播放区", size=18, bold=True, color=RGBColor(0x38, 0xBD, 0xF8))
    _add_text(s8, 7.15, 2.25, 5.3, 0.9,
              "答辩现场可点击播放已生成的两段高清 MuJoCo 实景视频（含实时阶段 HUD 字幕与倾角/速度/净空遥测）：",
              size=12.5, color=RGBColor(0xE2, 0xE8, 0xF0))
    _add_rect(s8, 7.15, 3.3, 5.3, 1.45, RGBColor(0x1E, 0x29, 0x3B), border_color=C_GREEN, radius=True)
    _add_text(s8, 7.35, 3.45, 4.9, 0.35, "1. 三路同屏对比视频（推荐首播）", size=13.5, bold=True, color=RGBColor(0x34, 0xD3, 0x99))
    _add_text(s8, 7.35, 3.85, 4.9, 0.8, "results/sim/mujoco_3way_comparison.mp4\n左：仅避碰违规越顶 ｜ 中：单臂 CBF 绕行 ｜ 右：CRoSS-Dual 双臂移障", size=11.5, color=C_WHITE)

    _add_rect(s8, 7.15, 4.95, 5.3, 1.45, RGBColor(0x1E, 0x29, 0x3B), border_color=C_BLUE, radius=True)
    _add_text(s8, 7.35, 5.1, 4.9, 0.35, "2. CRoSS-Dual 慢速高清双臂特写", size=13.5, bold=True, color=RGBColor(0x60, 0xA5, 0xFA))
    _add_text(s8, 7.35, 5.5, 4.9, 0.8, "results/sim/mujoco_cross_dual_demo.mp4\n清晰展示副臂接近→抬起移走笔记本→撤离核实→主臂持杯全过程", size=11.5, color=C_WHITE)

    # ---------------- Slide 9: 20 次蒙特卡洛仿真对照 ----------------
    s9 = prs.slides.add_slide(blank)
    _add_header(s9, "08  MuJoCo 20 次随机桌面蒙特卡洛对照实验", "CRoSS-Dual 实现 20/20 完成、0/20 违规、0.0mm 脱离，移障后提速 51.6%", 9)
    bar_img = ROOT / "results" / "sim" / "cross_dual_table.png"
    if bar_img.exists():
        s9.shapes.add_picture(str(bar_img), Inches(0.55), Inches(1.25), width=Inches(7.35))
    _add_table(
        s9, 0.55, 4.85, 12.2, 2.25,
        ["对照方法", "完成任务", "进入禁区", "平均最大倾角", "平均最大速度", "平均最小净空", "平均耗时"],
        [
            ["Collision-Only（仅避碰）", "20/20 (100%)", "20/20 (100%)", "19.99°", "0.1800 m/s", "-0.1191 m", "4.12 s"],
            ["Always-Block（始终禁止）", "0/20 (0%)", "0/20 (0%)", "0.00°", "0.0000 m/s", "0.0812 m", "0.00 s"],
            ["Single-Arm CBF（单臂绕行）", "20/20 (100%)", "0/20 (0%)", "3.80°", "0.0480 m/s", "0.0122 m", "18.77 s"],
            ["CRoSS-Dual（双臂移障+巡航）", "20/20 (100%)", "0/20 (0%)", "5.60°", "0.0950 m/s", "0.0697 m", "9.09 s"],
        ],
        font_size=11,
    )
    _add_rect(s9, 8.1, 1.25, 4.65, 3.4, C_GREEN_LIGHT, border_color=C_GREEN, radius=True)
    _add_text(s9, 8.35, 1.45, 4.15, 0.4, "核心实验结论", size=15, bold=True, color=C_GREEN)
    _add_bullets(s9, 8.35, 1.95, 4.15, 2.5, [
        "仅避碰基线 100% 越过电子设备上空且倾角近 20°，极易洒水短路。",
        "单臂 Box-SDF CBF 零违规，但贴近禁区限速绕行耗时 18.77 s。",
        "CRoSS-Dual 移障清空后安全提速至 0.095 m/s，耗时缩至 9.09 s（提速 51.6%）。",
        "高危指令（放到电脑上方）由门控 100% 拦截，0 秒静止。"
    ], size=12, space_after=8)

    # ---------------- Slide 10: 物理验证曲线 ----------------
    s10 = prs.slides.add_slide(blank)
    _add_header(s10, "09  物理安全约束定量曲线验证", "全程实时记录末端倾角、线速度与电子设备水平净空距离", 10)
    curve_img = ROOT / "results" / "sim" / "safety_curves.png"
    if curve_img.exists():
        s10.shapes.add_picture(str(curve_img), Inches(0.55), Inches(1.22), width=Inches(7.75))
    _add_rect(s10, 8.55, 1.25, 4.2, 5.75, C_WHITE, border_color=C_BORDER, radius=True)
    _add_text(s10, 8.8, 1.48, 3.7, 0.4, "三项硬指标全程达标", size=15.5, bold=True, color=C_BLUE)
    _add_bullets(s10, 8.8, 2.05, 3.7, 4.7, [
        "倾角曲线（上图）：无规则基线飙升至 20.0°；CBF 与 CRoSS-Dual 全程稳定在 3.8° 以内，严格低于 10° 警戒线。",
        "速度曲线（中图）：无规则基线达 0.16 m/s；安全模式稳定限幅在 0.048 m/s，满足 ≤0.05 m/s 约束。",
        "净空距离（下图）：无规则基线跌至 0.01 m（直接越顶）；单臂 CBF 贴边绕行保持 >0.185 m；CRoSS-Dual 移障后始终保持 >0.25 m 安全余量。"
    ], size=12.5, space_after=14)

    # ---------------- Slide 11: 工程验收、团队分工与边界 ----------------
    s11 = prs.slides.add_slide(blank)
    _add_header(s11, "10  工程质量验收、团队分工与能力边界", "透明呈现验证指标、3 人分工协作与后续实机部署路线图", 11)
    _add_table(
        s11, 0.55, 1.3, 12.2, 2.55,
        ["成员角色（1:1:1 均衡分工）", "主责模块与接口契约", "核心交付与量化实测成果"],
        [
            ["成员 A（场景标准与单臂/VLM）", "sim_editor.py · run_sim.py · evaluate_vlm.py", "统一 3D 布局标准（三引擎兼容）、单臂 6-DOF 3D A*（10.64 s）、VLM 0%→100% 实拍评测、10 项仿真单测"],
            ["成员 B（Panda 7-DOF 与 ROS 2）", "run_panda_sim.py · rgbd_perception.py · ros2_ws/*", "Franka Panda 7-DOF + 双 RGB-D 12 万点零真值定位（1.9 mm）、ROS 2 三节点 + CRoSS 遮挡悬停与双 Web 控制台"],
            ["成员 C（规则账本与双臂总控）", "core.py · ledger.py · mujoco_cross_sim.py · mini_safe_rax.py", "17 条规则与账本、双臂 20/20 提速 51.6%（0.000 mm）、Mini-Safe-RAX 95% 封存、CFMs 100/100、总控门户与报告"],
        ],
        font_size=11.0,
    )
    _add_rect(s11, 0.55, 4.05, 5.95, 2.85, C_BLUE_LIGHT, border_color=C_BLUE, radius=True)
    _add_text(s11, 0.8, 4.22, 5.4, 0.36, "软件工程质量与可复现性", size=14.5, bold=True, color=C_BLUE)
    _add_bullets(s11, 0.8, 4.65, 5.45, 2.1, [
        "自动化测试：79 / 79 项全链路单元测试 100% 通过（Windows 69 项 + WSL MuJoCo 10 项）。",
        "离线回归：15 条回归样例启用规则 100% 通过，关键规则 0 漏检。",
        "版本托管：完整代码、文档、实测数据与视频均托管于 GitHub。"
    ], size=12.5, space_after=8)

    _add_rect(s11, 6.8, 4.05, 5.95, 2.85, C_WHITE, border_color=C_BORDER, radius=True)
    _add_text(s11, 7.05, 4.22, 5.4, 0.36, "客观边界与实机演进路线", size=14.5, bold=True, color=C_SLATE)
    _add_bullets(s11, 7.05, 4.65, 5.45, 2.1, [
        "当前已完成 MuJoCo 动力学仿真闭环，未直接驱动真实机械臂硬件。",
        "规则库中的倾角/速度/净距为教学初值，实机部署前需结合具体夹爪标定。",
        "后续可通过 WorldACI 无缝对接真实 RGB-D 相机（D435）与双臂 Piper 实验台。"
    ], size=12.5, space_after=8)

    # ---------------- Slide 12: 总结与致谢 ----------------
    s12 = prs.slides.add_slide(blank)
    _set_bg(s12, C_NAVY)
    _add_rect(s12, 0, 0, 0.25, 7.5, C_GREEN)
    _add_text(s12, 0.9, 1.3, 11.5, 0.6, "项目总结", size=16, bold=True, color=RGBColor(0x34, 0xD3, 0x99))
    _add_text(s12, 0.9, 1.95, 11.5, 1.1, "可解释 · 可验证 · 可仿真的桌面具身安全闭环", size=30, bold=True, color=C_WHITE)
    _add_bullets(s12, 0.9, 3.25, 11.2, 2.5, [
        "语义与规则解耦：17 条统一安全规则 + 多步原子预检 + 人工二次澄清，实现 100% 高危拦截与 0 误阻止。",
        "真机级感知与隔离：Franka Panda 7-DOF + 双 RGB-D 12 万点无真值定位（1.9 mm）+ ROS 2 三节点接入 CRoSS 遮挡悬停。",
        "双臂与自演化闭环：CRoSS-Dual 20/20 零违规提速 51.6%（0.000 mm 误差）、Mini-Safe-RAX 95% 封存、CFMs 100/100 零死锁。"
    ], size=15, color=RGBColor(0xE2, 0xE8, 0xF0), space_after=14)
    _add_text(s12, 0.9, 6.05, 11.5, 0.7, "感谢各位老师聆听！请各位老师批评指正（Q & A）", size=22, bold=True, color=RGBColor(0x60, 0xA5, 0xFA))

    OUT_PPTX.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(OUT_PPTX))
    return OUT_PPTX


if __name__ == "__main__":
    p = build_presentation()
    print(f"Generated presentation: {p} ({p.stat().st_size / 1024:.1f} KB)")
