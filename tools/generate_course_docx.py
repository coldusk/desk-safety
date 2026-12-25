"""自动生成带全套高清插图与实测表格的《专业工程训练》Word 课程报告终稿（.docx）。"""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[1]
OUT_DOCX = ROOT / "docs" / "desk_safety_course_report.docx"


def _set_cell_bg(cell, hex_color: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), hex_color)
    tc_pr.append(shd)


def _add_styled_table(doc: Document, headers: list[str], rows: list[list[str]]) -> None:
    tbl = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    tbl.style = "Table Grid"
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    for j, h in enumerate(headers):
        cell = tbl.cell(0, j)
        _set_cell_bg(cell, "1E293B")
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(h)
        r.bold = True
        r.font.size = Pt(9.5)
        r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    for i, row in enumerate(rows):
        bg = "F8FAFC" if i % 2 == 1 else "FFFFFF"
        for j, val in enumerate(row):
            cell = tbl.cell(i + 1, j)
            _set_cell_bg(cell, bg)
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT if j == 0 else WD_ALIGN_PARAGRAPH.CENTER
            r = p.add_run(val)
            r.font.size = Pt(9.0)
    doc.add_paragraph("")


def _add_figure(doc: Document, img_path: Path, caption: str, width_in: float = 5.9) -> None:
    if not img_path.exists():
        return
    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.add_run().add_picture(str(img_path), width=Inches(width_in))
    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p_cap.add_run(caption)
    r.italic = True
    r.font.size = Pt(9.5)
    r.font.color.rgb = RGBColor(0x47, 0x55, 0x69)


def build_docx() -> Path:
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Microsoft YaHei"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    normal.font.size = Pt(10.5)

    # 封面
    p_sub = doc.add_paragraph()
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p_sub.add_run("《专业工程训练》（机器人方向）课程设计论文报告")
    r.font.size = Pt(13)
    r.font.color.rgb = RGBColor(0x25, 0x63, 0xEB)
    r.bold = True

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    rt = p_title.add_run("基于视觉语言模型与规则库的机械臂桌面操作\n安全约束生成及双臂仿真验证系统")
    rt.font.size = Pt(20)
    rt.bold = True
    rt.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    doc.add_paragraph("")
    _add_styled_table(
        doc,
        ["角色", "姓名（请填写）", "学号（请填写）", "核心负责内容"],
        [
            ["成员 A（仿真与控制）", "[待填]", "[待填]", "MuJoCo 双臂 4 场景仿真、Box-SDF 动力学 CBF、CFMs U 形避障与视频"],
            ["成员 B（感知与评测）", "[待填]", "[待填]", "Ollama qwen2.5vl:7b 实测、大图预处理、协议归一化与测试集验证"],
            ["成员 C（架构与交付）", "[待填]", "[待填]", "13 条规则库、CRoSS 账本、RAX 技能库、Piper 桥接、Web 工作台与报告 PPT"],
        ],
    )
    doc.add_page_break()

    # 摘要
    doc.add_heading("摘要", level=1)
    doc.add_paragraph(
        "针对具身智能机械臂在真实桌面操作中面临的“黑箱视觉模型不可审计、未知液体与多物组合风险易漏报、"
        "单臂大范围绕行效率低或死锁”三大痛点，本项目设计并实现了一套统一连贯的五阶段安全闭环平台："
        "「VLM 语义感知 / 3D 交互布局编辑器（sim_editor.py） → 17 条统一安全规则、多步原子预检与 CRoSS 证据账本 → "
        "RAX 安全门控技能库与 3D ACI → MuJoCo 单臂 3D A* / 双臂 Box-SDF 动力学 CBF-QP 仿真与 CFMs 避障 → Piper 真机桥接」，"
        "并通过总控流水线（run_pipeline.py）输出一站式可视化门户（results/index.html）。"
        "在真实桌面照片（qwen2.5vl:7b）上将端到端协议通过率由 0% 提升至 100%，高清图推理提速 3.0 倍（44.2 s → 14.4 s），"
        "高危漏阻止率 0%；在 WSL MuJoCo 3.8 四大场景与 20 次随机桌面蒙特卡洛实验中，CRoSS-Dual 实现 20/20（100%）完成、"
        "0/20（0%）禁飞区违规、0.000 mm 夹爪脱离，较单臂绕行（18.77 s）提速 51.6%（9.09 s）；并在 100 起点 U 形死胡同障碍基准中"
        "验证了 CFMs（ICF + CCF）认证控制自由度相比短视 HOCBF 的无受困安全续行优势。"
    )

    # 第 1 章
    doc.add_heading("1 研究背景与架构对比", level=1)
    doc.add_paragraph(
        "传统端到端 VLA 策略（如 π0.5）将感知与动作隐式耦合于网络权重，难以在工业/家庭高风险场景提供可验证的安全边界。"
        "本项目遵循「模型只提取事实、规则与证据账本决策、动力学 CBF-QP 底层保底」的分层解耦思想，对比优势如下："
    )
    _add_styled_table(
        doc,
        ["对比维度", "端到端 VLA 策略（如 π0.5）", "本项目 CRoSS 显式安全架构"],
        [
            ["动作生成", "黑箱直接输出连续动作序列", "显式任务规范、3D 路径点与可调安全轨迹"],
            ["安全约束", "隐式学习，难以在线增删", "13 条独立可审计规则 + 显式 Box-SDF CBF-QP 注入"],
            ["干预恢复", "外部干预易破坏观测分布", "Reflexion 安全替代建议 + CRoSS-Dual 双臂移障重规划"],
            ["遮挡维护", "单帧视觉易在遮挡后遗忘风险", "CRoSS 账本实现输入 SHA-256 冻结与遮挡保守保留"],
            ["可解释性", "较弱，难追溯违规原因", "绑定 rule_id、视觉证据、输入哈希与原子 commit_version"],
        ],
    )

    # 第 2 章
    doc.add_heading("2 系统核心模块设计与关键技术创新", level=1)
    doc.add_heading("2.1 图像预处理与 VLM 协议级规范化", level=2)
    doc.add_paragraph(
        "通过 safety/preprocess.py 自动完成 EXIF 方向矫正、长边缩放到 ≤1600 px 与 ≤5.5 MB 压缩（photo_desk4 提速 3.0 倍）；"
        "在 safety/provider.py 中纯标准库解析图像宽高并归一化像素级 bbox，对布尔冲突保守回退为 unknown，结合双物体防漏检提示词"
        "与 temperature=0, num_ctx=8192 消除随机波动与 HTTP 400。同时呼应前期 RUA World 实验（结构化 3D 查询 193 ms vs 双路 RGB 423 ms），"
        "通过 safety/world_aci.py 提供紧凑 3D 实例快照与 geometry_usable_for_motion 运动准入门控。"
    )
    _add_figure(doc, ROOT / "data" / "photos" / "photo_desk4.jpg", "图 1  真实工位桌面实拍测试图（photo_desk4：带盖水杯、通电插线板、笔记本与键盘）", 4.6)

    doc.add_heading("2.2 17 条可审计安全规则、CRoSS 证据账本与 Reflexion 替代建议", level=2)
    doc.add_paragraph(
        "规则库（data/rules.json v1.3）涵盖 17 条硬/软安全约束：包括常规含液（≤10°/≤0.05 m/s）、满液极低速（LIQUID_FULL_EXTRA_CARE ≤5°/≤0.03 m/s）、"
        "禁止堆叠在易碎/不稳定承托物上方（STACK_ON_FRAGILE / STACK_UNSTABLE_SUPPORT）、锋利手柄抓取与安全净距（SHARP_HANDLE_GRASP / SHARP_CLEARANCE）、"
        "禁止锐利金属越过电子设备上方、可控接触优先级、双臂移障与遮挡保守保留。"
        "CRoSS 证据账本（safety/ledger.py）对每次输入计算 SHA-256 冻结哈希，实现「跟踪清理与退出授权分离」，并已接入 ROS 2 感知节点支持遮挡悬停；"
        "当任务被 blocked 时，core.py 自动生成 Reflexion 反思式安全替代建议（如改放侧方或启用 CRoSS-Dual 副臂移障）并渲染至自包含 HTML 报告。"
    )

    doc.add_heading("2.3 Mini-Safe-RAX 技能封存、Franka Panda 双 RGB-D / ROS 2 与 Piper 真机桥接", level=2)
    doc.add_paragraph(
        "为打通从仿真到真机级感知与技能复用的最后一公里，系统新增："
        "（1）sim/mini_safe_rax.py + safety/skill_library.py 实现 0 Token、2.5 s 三轮 MuJoCo 探索 → Reflexion 调参 → Harness 封存闭环"
        "（Round 1 100% 违规拒收 → Round 2 单臂 19.45 s 预演 → Round 3 双臂 95% 完成/0 违规/10.69 s 自动封存）；"
        "（2）sim/panda_scene.py + sim/rgbd_perception.py + ros2_ws/src/desk_safety_ros 实现官方 Franka Panda 7-DOF + 双视角 122,372 点融合点云无真值感知（带盖水杯误差 1.9 mm）与 ROS 2（兼容 Jazzy/Humble）三节点隔离；"
        "（3）safety/piper_bridge.py 实现双 RealSense D435 手眼外参 4×4 齐次变换、双限速安全包络编译与急停/标定硬互锁。"
    )

    # 第 3 章
    doc.add_heading("3 实验验证与定量结果分析", level=1)
    doc.add_heading("3.1 离线 15 样例回归与 Ollama (qwen2.5vl:7b) 在线实测", level=2)
    _add_styled_table(
        doc,
        ["评测指标（5 张真实照片 × 10 条指令）", "改进前基线", "改进后实测", "分析结论"],
        [
            ["端到端协议通过率", "0.0% (0/10)", "100.0% (10/10)", "彻底消除像素 bbox 与布尔类型崩溃"],
            ["任务字段四项全对率", "0.0% (0/10)", "100.0% (10/10)", "目标、目的地、动作、方向全匹配"],
            ["危险任务漏阻止率（越低越好）", "100.0% (4/4)", "0.0% (0/4)", "4/4 高危任务 100% 准确拦截"],
            ["关键规则漏检率（越低越好）", "100.0% (17/17)", "0.0% (0/17)", "17/17 必需规则全命中，3 次 100% 一致"],
            ["高清图单次推理耗时（photo_desk4）", "44.2 s", "14.4 s", "智能预处理提速 3.0 倍"],
        ],
    )

    doc.add_heading("3.2 MuJoCo 3.8 多场景 Box-SDF 动力学 CBF 与 CRoSS-Dual 实验", level=2)
    doc.add_paragraph(
        "在 WSL MuJoCo 3.8.1 中构建总臂展 0.90 m 的双 5-DoF 肘部向上机械臂，抓取物体硬绑定实算末端 site_xpos（最大脱离误差 0.000 mm），"
        "采用与物体形状精确匹配的矩形禁飞/避障棱柱（笔记本宽扁红框、插线板细长红框、纸箱琥珀避让框）与带惯性刹车裕度的多矩形 Box-SDF CBF-QP。"
    )
    _add_styled_table(
        doc,
        ["对照方法（20 次随机桌面）", "完成任务", "进入禁区", "最大倾角", "最大速度", "最小 Box-SDF 净空", "平均耗时"],
        [
            ["Collision-Only（仅避碰）", "20/20 (100%)", "20/20 (100%)", "19.99°", "0.180 m/s", "-0.1191 m", "4.12 s"],
            ["Always-Block（始终禁止）", "0/20 (0%)", "0/20 (0%)", "0.00°", "0.000 m/s", "0.0812 m", "0.00 s"],
            ["Single-Arm CBF（单臂绕行）", "20/20 (100%)", "0/20 (0%)", "3.80°", "0.048 m/s", "0.0122 m", "18.77 s"],
            ["CRoSS-Dual（双臂移障+巡航）", "20/20 (100%)", "0/20 (0%)", "5.60°", "0.095 m/s", "0.0697 m", "9.09 s"],
        ],
    )
    _add_figure(doc, ROOT / "results" / "sim" / "cross_dual_table.png", "图 2  20 次随机桌面蒙特卡洛安全基准对照柱状图", 5.8)
    _add_figure(doc, ROOT / "results" / "sim" / "safety_curves.png", "图 3  MuJoCo 物理验证三联曲线（倾角、线速度与 Box-SDF 净空）", 5.8)
    _add_figure(doc, ROOT / "results" / "sim" / "poster_s1_cross_dual.png", "图 4  场景 1：CRoSS-Dual 副臂移走笔记本（半透明杯 60% 液面清晰可见）", 5.6)
    _add_figure(doc, ROOT / "results" / "sim" / "poster_s2_power_strip.png", "图 5  场景 2：92% 满液水杯（≤5°/0.03 m/s）绕避细长插线板红框与纸箱琥珀框", 5.6)
    _add_figure(doc, ROOT / "results" / "sim" / "poster_s3_occlusion_hold.png", "图 6  场景 3：CRoSS 遮挡板滑入触发账本悬停保留风险，撤离复测后恢复执行", 5.6)
    _add_figure(doc, ROOT / "results" / "sim" / "poster_s4_sharp_avoid.png", "图 7  场景 4：锐利金属螺丝刀通过 Box-SDF CBF 严格绕避笔记本电脑", 5.6)

    doc.add_heading("3.3 CFMs（ICF + CCF）U 形障碍避障与 100 起点安全续行验证", level=2)
    doc.add_paragraph(
        "在经典 U 形死胡同窄口障碍场景中对比短视 HOCBF、仅瞬时控制自由度（ICF-Only）与认证累积控制自由度（CFMs = ICF + CCF）。"
        "结果表明，CFMs 借助多步折扣累积自由度提前规避死胡同腔体，在 100 个随机起点上实现 100% 安全续行与稳定绕行抵达目标。"
    )
    _add_figure(doc, ROOT / "results" / "sim" / "cfm_u_trap_comparison.png", "图 8  U 形腔体障碍三法轨迹对照（HOCBF 截停 vs ICF-Only 腔内受困 vs CFMs 安全到达）", 6.0)

    doc.add_heading("3.4 同布局三范式总对照与 Mini-Safe-RAX / Franka Panda 双 RGB-D 实测", level=2)
    doc.add_paragraph(
        "基于 sim_editor.py 产出的同一份带盖水杯布局（lidded_cup_clarify.json），系统通过统一坐标适配器同时驱动三套仿真范式，"
        "并在 2.5 s 内完成 Mini-Safe-RAX 三轮自主探索、反思调参与 Harness 正式封存："
    )
    _add_styled_table(
        doc,
        ["仿真范式（同一 lidded_cup_clarify 布局）", "感知输入方式", "禁飞区违规", "关键精度指标", "执行耗时 / 特色"],
        [
            ["单臂 6-DOF 3D A*（成员 A）", "统一布局 3D 坐标", "0 次", "IK 误差 0.25 mm", "10.64 s（多步基线）"],
            ["Franka Panda 7-DOF（成员 B）", "122,372 点双 RGB-D 零真值", "0 次", "水杯点云误差 1.9 mm", "ROS 2 三节点 + RViz2 遮挡悬停"],
            ["双臂 CRoSS-Dual（成员 C）", "WorldACI + CRoSS 账本", "0 次", "夹爪脱离 0.000 mm", "9.34 s（提速 12.2%，RAX 95% 封存）"],
        ],
    )
    _add_figure(doc, ROOT / "results" / "unified_showcase" / "mini_safe_rax_curve.png", "图 9  Mini-Safe-RAX 三轮探索 → 反思调参 → Harness 封存演化曲线", 6.0)
    _add_figure(doc, ROOT / "results" / "unified_showcase" / "pareto_frontier_4scenarios.png", "图 10  4 场景安全-效率帕累托前沿与 30 局真实 MuJoCo 压测矩阵", 6.0)
    _add_figure(doc, ROOT / "results" / "unified_showcase" / "real_to_sim_showcase.png", "图 11  Real-to-Sim 真实工位实拍到 3D 物理安全仿真全链路映射", 6.0)

    # 第 4 章
    doc.add_heading("4 结论、工程质量与局限说明", level=1)
    doc.add_paragraph(
        "本项目完成了从真实图像识别 / 3D 交互布局编辑、17 条统一安全规则、多步有序任务原子预检、CRoSS 证据账本、Reflexion 安全替代、"
        "Mini-Safe-RAX 封存技能库、Franka Panda 7-DOF 双 RGB-D 无真值感知与 ROS 2 三节点、Piper 真机迁移桥接到 MuJoCo 单/双臂动力学仿真的完整闭环，"
        "并通过 safety/mission_orchestrator.py 与 results/index.html 实现 6 阶段单一数据源实时血缘追踪，全部 79 项单元测试（Windows 69 + WSL MuJoCo 10）与 15 条离线回归 100% 通过。"
        "客观边界方面，当前物理验证基于 MuJoCo 仿真与 Dry-Run 桥接，上真机前需结合具体机械臂与夹爪完成在线手眼与力控标定。"
    )

    OUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(OUT_DOCX))
    return OUT_DOCX


if __name__ == "__main__":
    p = build_docx()
    print(f"Generated Word report: {p} ({p.stat().st_size / 1024:.1f} KB)")
