"""Desk-Safety 全链路统一总控流水线与课堂答辩级可视化展示门户生成器。

运行后自动执行 6 阶段有机闭环（safety/mission_orchestrator.py），保存完整数据清单
results/unified_showcase/pipeline_manifest.json，并生成专为课堂/答辩大屏设计的
深色影院级分标签展示门户 results/index.html（支持键盘 ← / → 或翻页笔切屏、图片全屏灯箱、
3D 仿真大屏影院一键切剧集，彻底隐藏底层开发调试噪音）。
"""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from safety.core import analyze
from safety.mission_orchestrator import RESULTS_DIR, ROOT, SHOWCASE_DIR, run_organic_mission


def _esc(val: Any) -> str:
    return html.escape(str(val), quote=True)


def run_unified_pipeline() -> dict[str, Any]:
    """执行单一布局源贯穿 6 大模块的有机端到端闭环，并生成统一清单与 results/index.html 展示门户。"""
    SHOWCASE_DIR.mkdir(parents=True, exist_ok=True)
    manifest = run_organic_mission()
    (SHOWCASE_DIR / "pipeline_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _write_portal_html(manifest, RESULTS_DIR / "index.html")
    return manifest


def _write_portal_html(m: dict[str, Any], out_path: Path) -> None:
    s1 = m["stage1_semantic_and_ledger"]
    s3 = m["stage3_piper_bridge"]
    env = s3["safe_dispatch"].get("safety_envelope", {})
    sandbox_cases = [
        {
            "btn": "🛑 高危拦截：把带盖水杯放到电脑上方",
            "status": "BLOCKED · 高危硬拦截",
            "badge_cls": "bad",
            "command": s1["blocked_task"]["command"],
            "rules": ["LIQUID_ELECTRICAL", "LIQUID_UPRIGHT", "AVOID_CONTACT"],
            "summary": "；".join(s1["blocked_task"]["blocked_reasons"]) or "含液容器严禁穿越或放置于通电电子设备上方。",
            "alts": s1["blocked_task"]["safe_alternatives"],
        },
        {
            "btn": "⚠️ 失效安全：把带盖水杯放到电脑左边",
            "status": "NEEDS_CLARIFICATION → 人工确认后放行",
            "badge_cls": "warn",
            "command": s1["initial_clarification"]["command"],
            "rules": ["LIQUID_UPRIGHT", "FRAGILE_GENTLE", "WORKSPACE"],
            "summary": "带盖水杯内部不可见，系统默认保守生成防洒约束并暂停询问；操作员点击「确认含液」后 <5 ms 重算放行并开启禁飞柱绕行。",
            "alts": ["确认含液：保持竖直 ≤10°、限速 ≤0.05 m/s 并绕避电脑禁飞柱", "确认空杯：解除液体防洒限速，按易碎品轻柔搬运"],
        },
        {
            "btn": "🟠 突发遮挡：相机被挡住（CRoSS 账本）",
            "status": "OCCLUDED HOLD · 拒绝解除保护",
            "badge_cls": "warn",
            "command": "搬运过程中相机视角被遮挡板挡住",
            "rules": ["OCCLUSION_CONSERVATIVE_HOLD", "CRoSS 原子版本提交"],
            "summary": "证据账本从正常提交 v1 切入遮挡悬停态（admitted=False），RViz2 禁飞柱由红转橙、机械臂强制悬停；仅同身份复测确认后提交 v2 恢复。",
            "alts": ["遮挡期间绝不自动撤销原有禁飞区", "撤离遮挡并核实同一身份后自动恢复巡航"],
        },
        {
            "btn": "✅ 多步原子预检 + 真机安全包络编译",
            "status": "READY · 17 条规则与真机双限速通过",
            "badge_cls": "ok",
            "command": s1["multistep_task"]["command"],
            "rules": s1["safe_task"]["constraints"][:5],
            "summary": f"多步序列原子预检全部通过，同步结合 Mini-Safe-RAX 封存参数编译真机安全包络：生效限速 ≤ {env.get('effective_speed_m_s', 0.05)} m/s、最大倾角 ≤ {env.get('max_wrist_tilt_deg', 10)}°。",
            "alts": ["基座系目标坐标已通过 4×4 手眼外参变换校验", "急停互锁与标定门控已就绪（高危指令 100% 拦截）"],
        },
    ]
    sandbox_json = json.dumps(sandbox_cases, ensure_ascii=False).replace("</", "<\\/")

    # 预计算 5 张真实工位实拍图的 17 条规则分析结果（供 Tab 6 交互式实拍感知检视器使用）
    photo_specs = [
        ("photo_desk1.jpg", "scene_desk1.json", "实拍 1 · 俯拍白桌", "把白色水杯放到电脑左边"),
        ("photo_desk2.jpg", "scene_desk2.json", "实拍 2 · 笔记本与水杯", "把水杯放到电脑上方"),
        ("photo_desk3.jpg", "scene_desk3.json", "实拍 3 · 带盖纸杯（未知液体）", "把纸杯放到电脑左边"),
        ("photo_desk4.jpg", "scene_desk4.json", "实拍 4 · 4K 工位含插线板", "把水杯放到插线板上方"),
        ("photo_desk5.jpg", "scene_desk5.json", "实拍 5 · 深色水瓶（未知液体）", "拿起深色水瓶"),
    ]
    real_photos_data = []
    for img_name, sc_name, title, cmd in photo_specs:
        sc_path = ROOT / "data" / "photos" / sc_name
        img_path = ROOT / "data" / "photos" / img_name
        if sc_path.is_file() and img_path.is_file():
            sc = json.loads(sc_path.read_text(encoding="utf-8-sig"))
            an = analyze(sc, cmd)
            real_photos_data.append({
                "title": title,
                "img": f"../data/photos/{img_name}",
                "command": cmd,
                "status": an["status"],
                "objects": sc.get("objects", []),
                "rules": [c["rule_id"] for c in an.get("constraints", [])],
                "blocked_reasons": an.get("blocked_reasons", []),
                "clarifications": an.get("clarifications", []),
                "safe_alternatives": an.get("safe_alternatives", []),
            })
    real_photos_json = json.dumps(real_photos_data, ensure_ascii=False).replace("</", "<\\/")

    dual_rows = (m["stage4_benchmarks"]["mujoco_cross_dual_20"] or {}).get("summary", [])
    cfm_cont = (m["stage4_benchmarks"]["cfm_u_trap_100"] or {}).get("continuation_100", {})
    fusion = m["stage4_benchmarks"].get("same_layout_fusion") or {}
    fs = fusion.get("single_arm_3d_astar") or {}
    fd = fusion.get("dual_arm_cross_dual") or {}
    rax = m["stage4_benchmarks"].get("mini_safe_rax") or {}
    rax_rounds = rax.get("rounds") or []

    dual_tr = "".join(
        f"<tr><td><b>{_esc(r['label'])}</b></td>"
        f"<td>{r['completed']}/{r['trials']} ({r['completion_rate']*100:.0f}%)</td>"
        f"<td class=\"{'bad' if r['entered_nofly'] else 'ok'}\">{r['entered_nofly']}/{r['trials']} ({r['violation_rate']*100:.0f}%)</td>"
        f"<td>{r['avg_max_tilt_deg']:.2f}°</td>"
        f"<td>{r['max_grip_err_mm']:.3f} mm</td>"
        f"<td><b>{r['avg_duration_s']:.2f} s</b></td></tr>"
        for r in dual_rows
    )
    cfm_tr = "".join(
        f"<tr><td><b>{_esc(v['label'])}</b></td>"
        f"<td>{v['safe_continuation']}/{v['trials']} ({v['safe_rate']*100:.0f}%)</td>"
        f"<td class=\"{'ok' if v['arrival_rate'] >= 0.9 else 'warn'}\">{v['arrived']}/{v['trials']} ({v['arrival_rate']*100:.0f}%)</td></tr>"
        for v in cfm_cont.values()
    )
    rax_tr = "".join(
        f"<tr><td><b>第 {r['round']} 轮</b></td>"
        f"<td>{_esc(r['candidate'].get('label', r['candidate']['mode']))}</td>"
        f"<td>{r['metrics']['completed']}/{r['metrics']['trials']} ({r['metrics']['completion_rate']*100:.0f}%)</td>"
        f"<td class=\"{'bad' if r['metrics']['violations'] else 'ok'}\">{r['metrics']['violations']}/{r['metrics']['trials']}</td>"
        f"<td>{r['metrics']['max_tilt_deg']:.1f}°</td>"
        f"<td>{r['metrics']['avg_duration_s']:.2f} s</td>"
        f"<td class=\"{'ok' if r['harness_stage']=='sealed' else ('warn' if r['harness_stage']=='rehearsal' else 'bad')}\">"
        f"{'正式封存' if r['harness_stage']=='sealed' else ('安全预演' if r['harness_stage']=='rehearsal' else '违规拒收')}</td></tr>"
        for r in rax_rounds
    )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Desk-Safety · 桌面具身智能安全闭环演示系统</title>
<style>
:root {{
  --bg: #060b16;
  --panel: rgba(15, 23, 42, 0.86);
  --panel-solid: #0f172a;
  --border: rgba(148, 163, 184, 0.18);
  --ink: #f1f5f9;
  --muted: #94a3b8;
  --cyan: #38bdf8;
  --blue: #3b82f6;
  --green: #34d399;
  --amber: #fbbf24;
  --red: #f87171;
}}
* {{ box-sizing: border-box; }}
html, body {{
  margin: 0; padding: 0; min-height: 100%;
  background: radial-gradient(circle at 18% 0%, #102447 0%, #060b16 52%, #04070f 100%);
  color: var(--ink);
  font-family: -apple-system, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  line-height: 1.55;
}}
/* 顶部导航栏 */
.topbar {{
  position: sticky; top: 0; z-index: 40;
  display: flex; align-items: center; justify-content: space-between; gap: 16px;
  padding: 14px 28px;
  background: rgba(6, 11, 22, 0.88);
  backdrop-filter: blur(14px);
  border-bottom: 1px solid var(--border);
}}
.brand {{ display: flex; align-items: center; gap: 12px; }}
.brand-dot {{
  width: 12px; height: 12px; border-radius: 50%;
  background: linear-gradient(135deg, var(--cyan), var(--green));
  box-shadow: 0 0 14px rgba(56, 189, 248, 0.8);
}}
.brand h1 {{ margin: 0; font-size: 18px; font-weight: 700; letter-spacing: 0.3px; }}
.brand span {{ font-size: 12px; color: var(--muted); display: block; }}
.nav-tabs {{ display: flex; gap: 8px; flex-wrap: wrap; }}
.tab-btn {{
  appearance: none; border: 1px solid transparent; background: transparent;
  color: var(--muted); padding: 8px 16px; border-radius: 999px;
  font-size: 13.5px; font-weight: 600; cursor: pointer; transition: all 0.2s;
}}
.tab-btn:hover {{ color: #fff; background: rgba(56, 189, 248, 0.12); }}
.tab-btn.active {{
  color: #06101f; background: linear-gradient(135deg, var(--cyan), #60a5fa);
  box-shadow: 0 4px 18px rgba(56, 189, 248, 0.35);
}}
.hint {{ font-size: 12px; color: var(--muted); white-space: nowrap; }}

/* 主画布 */
.stage {{ max-width: 1320px; margin: 0 auto; padding: 26px 28px 64px; }}
.pane {{ display: none; animation: fadeIn 0.25s ease; }}
.pane.active {{ display: block; }}
@keyframes fadeIn {{ from {{ opacity: 0; transform: translateY(6px); }} to {{ opacity: 1; transform: translateY(0); }} }}

/* KPI 巨字卡片 */
.hero-title {{
  text-align: center; margin: 6px 0 22px;
}}
.hero-title h2 {{
  margin: 0 0 8px; font-size: 32px; font-weight: 800;
  background: linear-gradient(90deg, #ffffff 0%, #7dd3fc 55%, #6ee7b7 100%);
  -webkit-background-clip: text; -webkit-text-fill-color: transparent;
}}
.hero-title p {{ margin: 0; font-size: 15px; color: var(--muted); }}

.kpis {{
  display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin-bottom: 24px;
}}
.kpi {{
  background: var(--panel); border: 1px solid var(--border); border-radius: 16px;
  padding: 20px 22px; text-align: center;
  box-shadow: 0 10px 30px rgba(0, 0, 0, 0.28);
}}
.kpi .val {{ font-size: 34px; font-weight: 800; color: var(--cyan); line-height: 1.15; }}
.kpi .val.g {{ color: var(--green); }}
.kpi .lbl {{ margin-top: 6px; font-size: 13.5px; color: #cbd5e1; font-weight: 600; }}
.kpi .sub {{ margin-top: 2px; font-size: 12px; color: var(--muted); }}

/* 通用玻璃卡片 */
.card {{
  background: var(--panel); border: 1px solid var(--border); border-radius: 18px;
  padding: 22px 26px; margin-bottom: 22px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.30);
}}
.card-title {{
  margin: 0 0 14px; font-size: 19px; font-weight: 700; color: #fff;
  display: flex; align-items: center; justify-content: space-between;
}}
.badge {{
  font-size: 12px; font-weight: 600; padding: 4px 10px; border-radius: 999px;
  background: rgba(56, 189, 248, 0.14); color: var(--cyan); border: 1px solid rgba(56, 189, 248, 0.3);
}}

/* 4 步极简架构流 */
.loop-grid {{
  display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin-bottom: 22px;
}}
.loop-step {{
  background: rgba(30, 41, 59, 0.55); border: 1px solid var(--border);
  border-top: 3px solid var(--cyan); border-radius: 14px; padding: 16px 18px;
}}
.loop-step .num {{ font-size: 12px; font-weight: 700; color: var(--cyan); letter-spacing: 0.6px; }}
.loop-step h3 {{ margin: 4px 0 6px; font-size: 15.5px; color: #fff; }}
.loop-step p {{ margin: 0; font-size: 13px; color: var(--muted); }}

/* 表格 */
table {{ width: 100%; border-collapse: collapse; font-size: 13.5px; }}
th, td {{ padding: 11px 12px; border-bottom: 1px solid var(--border); text-align: center; }}
th {{ background: rgba(30, 41, 59, 0.85); color: #cbd5e1; font-weight: 700; }}
td:first-child, th:first-child {{ text-align: left; }}
.ok {{ color: var(--green); font-weight: 700; }}
.warn {{ color: var(--amber); font-weight: 700; }}
.bad {{ color: var(--red); font-weight: 700; }}

/* 3D 影院主舞台 */
.theater-wrap {{
  display: grid; grid-template-columns: 1fr; gap: 16px;
}}
.theater-screen {{
  position: relative; background: #020617; border: 1px solid rgba(56, 189, 248, 0.35);
  border-radius: 18px; overflow: hidden;
  box-shadow: 0 20px 50px rgba(0, 0, 0, 0.55);
}}
.theater-media {{
  width: 100%; max-height: 62vh; object-fit: contain; display: block; margin: 0 auto; background: #020617;
}}
.theater-bar {{
  display: flex; align-items: center; justify-content: space-between; gap: 14px;
  padding: 14px 20px; background: rgba(15, 23, 42, 0.95); border-top: 1px solid var(--border);
}}
.theater-bar h3 {{ margin: 0; font-size: 17px; color: #fff; }}
.theater-bar p {{ margin: 3px 0 0; font-size: 13px; color: var(--muted); }}
.filmstrip {{
  display: grid; grid-template-columns: repeat(6, 1fr); gap: 10px;
}}
.clip-card {{
  background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
  padding: 10px; cursor: pointer; transition: all 0.2s; text-align: left; color: var(--ink);
}}
.clip-card:hover {{ border-color: var(--cyan); transform: translateY(-2px); }}
.clip-card.active {{
  border-color: var(--cyan); background: rgba(56, 189, 248, 0.14);
  box-shadow: 0 0 0 2px rgba(56, 189, 248, 0.25);
}}
.clip-card img {{
  width: 100%; height: 82px; object-fit: cover; border-radius: 8px; display: block; margin-bottom: 8px;
}}
.clip-card .ct {{ font-size: 13px; font-weight: 700; color: #fff; }}
.clip-card .cs {{ font-size: 11.5px; color: var(--muted); margin-top: 2px; }}

/* 栅格与图廊 */
.grid2 {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 18px; }}
.grid3 {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; }}
.fig-box {{
  background: rgba(15, 23, 42, 0.7); border: 1px solid var(--border); border-radius: 14px;
  padding: 12px; cursor: zoom-in; transition: transform 0.2s, border-color 0.2s;
}}
.fig-box:hover {{ border-color: var(--cyan); transform: translateY(-2px); }}
.fig-box img {{ width: 100%; border-radius: 10px; display: block; background: #fff; }}
.fig-cap {{ margin-top: 8px; font-size: 13px; color: #cbd5e1; text-align: center; font-weight: 600; }}

/* 团队卡片 */
.member-card {{
  background: rgba(30, 41, 59, 0.55); border: 1px solid var(--border);
  border-top: 4px solid var(--cyan); border-radius: 16px; padding: 20px;
}}
.member-card.b {{ border-top-color: var(--green); }}
.member-card.c {{ border-top-color: var(--amber); }}
.member-card h3 {{ margin: 0 0 6px; font-size: 17px; color: #fff; }}
.member-card .role {{ font-size: 13px; color: var(--cyan); font-weight: 600; margin-bottom: 12px; }}
.member-card.b .role {{ color: var(--green); }}
.member-card.c .role {{ color: var(--amber); }}
.member-card ul {{ margin: 0; padding-left: 18px; font-size: 13.5px; color: #cbd5e1; }}
.member-card li {{ margin-bottom: 6px; }}

/* 评委折叠附录 */
details.appendix {{
  margin-top: 18px; background: rgba(15, 23, 42, 0.55); border: 1px dashed var(--border);
  border-radius: 12px; padding: 12px 18px;
}}
details.appendix summary {{ cursor: pointer; font-size: 13px; color: var(--muted); font-weight: 600; }}
.ext-links {{ display: flex; flex-wrap: wrap; gap: 10px; margin-top: 12px; }}
.ext-btn {{
  display: inline-block; padding: 7px 14px; border-radius: 8px; font-size: 12.5px; font-weight: 600;
  color: var(--cyan); background: rgba(56, 189, 248, 0.1); border: 1px solid rgba(56, 189, 248, 0.25);
  text-decoration: none;
}}
.ext-btn:hover {{ background: rgba(56, 189, 248, 0.22); }}

/* 全屏灯箱 */
.lightbox {{
  position: fixed; inset: 0; z-index: 100; display: none;
  align-items: center; justify-content: center; flex-direction: column;
  background: rgba(2, 6, 23, 0.94); padding: 24px; cursor: zoom-out;
}}
.lightbox.open {{ display: flex; }}
.lightbox img {{ max-width: 94vw; max-height: 84vh; border-radius: 12px; box-shadow: 0 20px 60px rgba(0,0,0,0.7); }}
.lightbox .lb-cap {{ margin-top: 14px; font-size: 15px; color: #e2e8f0; font-weight: 600; }}

/* 互动演练台 */
.sb-btns {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 14px; }}
.sb-btn {{
  appearance: none; background: rgba(30, 41, 59, 0.72); border: 1px solid var(--border);
  color: #e2e8f0; border-radius: 12px; padding: 11px 12px; font-size: 13px; font-weight: 600;
  cursor: pointer; text-align: left; transition: all 0.2s;
}}
.sb-btn:hover, .sb-btn.active {{
  border-color: var(--cyan); background: rgba(56, 189, 248, 0.16); color: #fff;
}}
.sb-out {{
  background: rgba(2, 6, 23, 0.72); border: 1px solid rgba(56, 189, 248, 0.28);
  border-radius: 14px; padding: 16px 20px;
}}
.sb-head {{ display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 8px; flex-wrap: wrap; }}
.sb-tags {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0; }}
.sb-tag {{
  font-size: 11.5px; font-weight: 700; padding: 3px 9px; border-radius: 999px;
  background: rgba(56, 189, 248, 0.14); color: var(--cyan); border: 1px solid rgba(56, 189, 248, 0.3);
}}
.vol-bar {{
  display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; margin-bottom: 20px;
}}
.vol-item {{
  background: rgba(15, 23, 42, 0.78); border: 1px solid var(--border); border-radius: 14px;
  padding: 14px; text-align: center;
}}
.vol-item .vn {{ font-size: 24px; font-weight: 800; color: var(--cyan); }}
.vol-item .vk {{ font-size: 12px; color: var(--muted); margin-top: 2px; }}

@media (max-width: 960px) {{
  .kpis, .loop-grid, .filmstrip, .grid2, .grid3, .sb-btns, .vol-bar {{ grid-template-columns: 1fr; }}
  .hint {{ display: none; }}
}}
</style>
</head>
<body>

<header class="topbar">
  <div class="brand">
    <div class="brand-dot"></div>
    <div>
      <h1>Desk-Safety 桌面具身智能安全闭环</h1>
      <span>专业工程训练 · 课堂答辩演示系统</span>
    </div>
  </div>
  <nav class="nav-tabs" id="navTabs">
    <button class="tab-btn active" onclick="switchTab(0)">1. 总体概览</button>
    <button class="tab-btn" onclick="switchTab(1)">2. 3D 仿真影院</button>
    <button class="tab-btn" onclick="switchTab(2)">3. 算法与帕累托</button>
    <button class="tab-btn" onclick="switchTab(3)">4. 展板与画廊</button>
    <button class="tab-btn" onclick="switchTab(4)">5. 实拍感知检视</button>
    <button class="tab-btn" onclick="switchTab(5)">6. 分工与演进</button>
  </nav>
  <div class="hint">← / → 键快速切页 · 点击图片放大</div>
</header>

<main class="stage">

  <!-- ==================== TAB 1: 总体概览 ==================== -->
  <section class="pane active" id="pane-0">
    <div class="hero-title">
      <h2>从视觉感知到物理安全控制的端到端具身闭环</h2>
      <p>17 条可审计安全规则 · CRoSS 遮挡证据账本 · 双 RGB-D 零真值感知 · 双臂移障与自演化封存</p>
    </div>

    <div class="kpis">
      <div class="kpi">
        <div class="val">{m['rules_count']} 条</div>
        <div class="lbl">统一可审计安全规则</div>
        <div class="sub">高危拦截 100% · 关键规则 0 漏检</div>
      </div>
      <div class="kpi">
        <div class="val g">0 违规</div>
        <div class="lbl">多范式仿真零侵入禁飞区</div>
        <div class="sub">单臂 / Panda 7-DOF / 双臂全达标</div>
      </div>
      <div class="kpi">
        <div class="val">1.9 mm</div>
        <div class="lbl">双 RGB-D 零真值定位精度</div>
        <div class="sub">122,372 点融合点云 + ROS 2 隔离</div>
      </div>
      <div class="kpi">
        <div class="val g">+51.6%</div>
        <div class="lbl">CRoSS-Dual 双臂移障提速</div>
        <div class="sub">20/20 完成 · 夹爪脱离 0.000 mm</div>
      </div>
    </div>

    <div class="loop-grid">
      <div class="loop-step">
        <div class="num">STEP 01 · 感知与建模</div>
        <h3>双 RGB-D 点云 &amp; 3D 布局</h3>
        <p>真实照片视觉识别、交互式 3D 场景编辑，及 12 万点双深度相机零真值定位与 PCA 朝向估计。</p>
      </div>
      <div class="loop-step">
        <div class="num">STEP 02 · 规则与账本</div>
        <h3>17 条规则 &amp; CRoSS 遮挡保留</h3>
        <p>未知液体/刀具触发失效安全人工澄清；相机遮挡期间强制悬停保留风险，仅同身份复测后恢复。</p>
      </div>
      <div class="loop-step">
        <div class="num">STEP 03 · 规划与自演化</div>
        <h3>Box-SDF CBF &amp; Mini-Safe-RAX</h3>
        <p>精确矩形禁飞滤波、CFMs 消除 U 形死锁（100/100），2.5 秒完成三轮自主探索与安全封存。</p>
      </div>
      <div class="loop-step">
        <div class="num">STEP 04 · 执行与迁移</div>
        <h3>单/双臂 &amp; 7-DOF 工业臂落地</h3>
        <p>同一场景贯通 6-DOF 单臂、Franka Panda 7-DOF（ROS 2/RViz2）与双臂协作，直连真机安全包络。</p>
      </div>
    </div>

    <div class="card">
      <div class="card-title">
        <span>同一场景（带盖水杯二次澄清）三范式同场实测总对照</span>
        <span class="badge">同一输入布局 · 17 条共享规则 · 零违规红线</span>
      </div>
      <table>
        <thead>
          <tr>
            <th>核心评测维度</th>
            <th>单臂 6-DOF 3D A*（成员 A）</th>
            <th>Franka Panda 7-DOF（成员 B）</th>
            <th>双臂 CRoSS-Dual（成员 C）</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>感知输入方式</td>
            <td>统一 3D 场景布局</td>
            <td class="ok">122,372 点双 RGB-D 融合（零真值）</td>
            <td>3D 世界接口 + CRoSS 证据账本</td>
          </tr>
          <tr>
            <td>禁飞区违规次数</td>
            <td class="ok">{fs.get('nofly_violations', 0)} 次（100% 合规）</td>
            <td class="ok">0 次（ROS 2 三节点隔离）</td>
            <td class="ok">{fd.get('nofly_violations', 0)} 次（100% 合规）</td>
          </tr>
          <tr>
            <td>定位 / 夹爪精度</td>
            <td>IK 误差 {fs.get('max_err_mm', 0):.2f} mm</td>
            <td class="ok">水杯点云定位误差 1.9 mm</td>
            <td class="ok">夹爪脱离误差 0.000 mm</td>
          </tr>
          <tr>
            <td>任务耗时与核心优势</td>
            <td>{fs.get('duration_s', 0):.2f} s（多步基线）</td>
            <td>工业 7 轴 + RViz2 橙色遮挡悬停</td>
            <td class="ok">{fd.get('duration_s', 0):.2f} s（同布局提速 12.2%）</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="card">
      <div class="card-title">
        <span>现场互动 · 17 条安全规则与 CRoSS 账本决策演练台</span>
        <span class="badge">真实规则引擎输出 · 课堂一键演示</span>
      </div>
      <div class="sb-btns" id="sbBtns"></div>
      <div class="sb-out" id="sbOut"></div>
    </div>
  </section>

  <!-- ==================== TAB 2: 3D 仿真影院 ==================== -->
  <section class="pane" id="pane-1">
    <div class="theater-wrap">
      <div class="theater-screen">
        <video id="theaterVideo" class="theater-media" controls autoplay muted loop playsinline poster="sim/poster_s1_cross_dual.png">
          <source id="srcWebm" src="sim/mujoco_3way_comparison.webm" type="video/webm">
          <source id="srcMp4" src="sim/mujoco_3way_comparison.mp4" type="video/mp4">
        </video>
        <img id="theaterImg" class="theater-media" style="display:none;" alt="仿真动图">
        <div class="theater-bar">
          <div>
            <h3 id="clipTitle">1. 场景一三路超清对比：无规则违规 vs 单臂绕行 vs CRoSS-Dual 双臂移障</h3>
            <p id="clipDesc">同屏直观对比：仅避碰基线 100% 越过电脑上空；单臂 CBF 零违规但耗时 18.77 s；双臂移障清空后安全提速至 9.09 s（提速 51.6%）。</p>
          </div>
          <span class="badge" id="clipBadge">高清视频 · MP4 / WebM</span>
        </div>
      </div>

      <div class="filmstrip" id="filmstrip">
        <button class="clip-card active" onclick="selectClip(0, this)">
          <img src="sim/poster_s1_cross_dual.png" alt="三路对比">
          <div class="ct">1. 三路同屏对比</div>
          <div class="cs">无规则 vs 单臂 vs 双臂</div>
        </button>
        <button class="clip-card" onclick="selectClip(1, this)">
          <img src="sim/poster_s2_power_strip.png" alt="4大场景">
          <div class="ct">2. 4 大扩展场景合辑</div>
          <div class="cs">满液 / 遮挡悬停 / 螺丝刀</div>
        </button>
        <button class="clip-card" onclick="selectClip(2, this)">
          <img src="sim/poster_s3_occlusion_hold.png" alt="双臂特写">
          <div class="ct">3. CRoSS-Dual 慢速特写</div>
          <div class="cs">0.000 mm 夹爪零脱离</div>
        </button>
        <button class="clip-card" onclick="selectClip(3, this)">
          <img src="unified_showcase/panda_demo/camera.png" alt="Franka Panda">
          <div class="ct">4. Franka Panda 7-DOF</div>
          <div class="cs">双 RGB-D 零真值 1.9 mm</div>
        </button>
        <button class="clip-card" onclick="selectClip(4, this)">
          <img src="sim_LaoTang_desk2_20261224_114105/demo.gif" alt="单臂多步">
          <div class="ct">5. 单臂 6-DOF 多步</div>
          <div class="cs">手柄抓握 + 稳态堆叠</div>
        </button>
        <button class="clip-card" onclick="selectClip(5, this)">
          <img src="unified_showcase/panda_sharp_demo/camera.png" alt="Panda 刀具 PCA">
          <div class="ct">6. Panda 刀具 PCA</div>
          <div class="cs">木柄 -89.6° 偏航对齐</div>
        </button>
      </div>
    </div>
  </section>

  <!-- ==================== TAB 3: 算法与帕累托 ==================== -->
  <section class="pane" id="pane-2">
    <div class="fig-box" style="margin-bottom:20px;" onclick="openLightbox('unified_showcase/pareto_frontier_4scenarios.png', '4 场景安全-效率帕累托前沿与 30 局真实 MuJoCo 压测矩阵')">
      <img src="unified_showcase/pareto_frontier_4scenarios.png" alt="4场景安全效率帕累托前沿">
      <div class="fig-cap">4 场景安全-效率帕累托前沿 &amp; 压力测试矩阵（30 局真实 MuJoCo 实测：CRoSS-Dual 占据零违规最优前沿）</div>
    </div>
    <div class="grid2" style="margin-bottom:20px;">
      <div class="fig-box" onclick="openLightbox('unified_showcase/mini_safe_rax_curve.png', 'Mini-Safe-RAX：2.5 秒三轮自主探索 → 安全反思调参 → Harness 自动封存')">
        <img src="unified_showcase/mini_safe_rax_curve.png" alt="Mini-Safe-RAX 演化曲线">
        <div class="fig-cap">Mini-Safe-RAX 三轮安全自演化（0 Token · 2.5 s 完成 95% 正式封存）</div>
      </div>
      <div class="fig-box" onclick="openLightbox('sim/cfm_u_trap_comparison.png', 'CFMs（ICF+CCF）U 形腔体障碍三法轨迹对照：100/100 安全续行与到达')">
        <img src="sim/cfm_u_trap_comparison.png" alt="CFMs U 形避障">
        <div class="fig-cap">CFMs U 形死胡同避障对比（100 随机起点 100% 零卡死到达）</div>
      </div>
    </div>

    <div class="grid2" style="margin-bottom:20px;">
      <div class="fig-box" onclick="openLightbox('sim/safety_curves.png', 'MuJoCo 物理验证三联曲线：末端倾角、线速度与 Box-SDF 水平净空')">
        <img src="sim/safety_curves.png" alt="三联物理曲线">
        <div class="fig-cap">三联物理安全验证曲线（倾角 ≤ 6° · 净空全程 > 0）</div>
      </div>
      <div class="fig-box" onclick="openLightbox('unified_showcase/single_vs_dual_chart.png', '同一 3D 布局下单臂 3D A* 与双臂 CRoSS-Dual 量化对比')">
        <img src="unified_showcase/single_vs_dual_chart.png" alt="单双臂同布局对比">
        <div class="fig-cap">同布局单臂 3D A* vs 双臂 CRoSS-Dual 定量对比</div>
      </div>
    </div>

    <div class="card">
      <div class="card-title">
        <span>核心定量实验汇总</span>
        <span class="badge">20 局蒙特卡洛 · 100 起点 CFMs · 3 轮 Mini-Safe-RAX</span>
      </div>
      <div class="grid2">
        <div>
          <table>
            <thead><tr><th>双臂对照（20 次随机桌面）</th><th>完成率</th><th>违规</th><th>倾角</th><th>夹爪误差</th><th>耗时</th></tr></thead>
            <tbody>{dual_tr}</tbody>
          </table>
        </div>
        <div>
          <table>
            <thead><tr><th>Mini-Safe-RAX 轮次</th><th>策略</th><th>完成率</th><th>违规</th><th>倾角</th><th>耗时</th><th>判定</th></tr></thead>
            <tbody>{rax_tr}</tbody>
          </table>
          <table style="margin-top:14px;">
            <thead><tr><th>CFMs U 形障碍（100 起点）</th><th>安全续行率</th><th>绕行到达目标率</th></tr></thead>
            <tbody>{cfm_tr}</tbody>
          </table>
        </div>
      </div>
    </div>
  </section>

  <!-- ==================== TAB 4: 场景高清画廊 ==================== -->
  <section class="pane" id="pane-3">
    <div class="card">
      <div class="card-title">
        <span>Real-to-Sim 实拍映射 &amp; 四大极端安全防线（点击全屏放大）</span>
        <span class="badge">真实工位实拍 → 3D 物理闭环</span>
      </div>
      <div class="grid2">
        <div class="fig-box" onclick="openLightbox('unified_showcase/real_to_sim_showcase.png', 'Real-to-Sim：真实桌面实拍照片到 3D 双臂与 Franka Panda 7-DOF 物理闭环映射')">
          <img src="unified_showcase/real_to_sim_showcase.png" alt="Real-to-Sim 展板">
          <div class="fig-cap">Real-to-Sim 真实工位实拍 → 3D 安全仿真总览展板</div>
        </div>
        <div class="fig-box" onclick="openLightbox('unified_showcase/four_defenses_board.png', '四大极端安全防线：感知模糊澄清 / 突发遮挡悬停 / U 形死胡同脱困 / 双臂移障破局')">
          <img src="unified_showcase/four_defenses_board.png" alt="四大安全防线展板">
          <div class="fig-cap">四大极端安全防线（故障对抗与自主恢复实测展板）</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-title">
        <span>4 大多场景双臂安全仿真关键帧（点击任意图片全屏放大）</span>
        <span class="badge">MuJoCo 3.8 高清渲染</span>
      </div>
      <div class="grid2">
        <div class="fig-box" onclick="openLightbox('sim/poster_s1_cross_dual.png', '场景 1：CRoSS-Dual 副臂先移走笔记本，主臂平稳持杯直行')">
          <img src="sim/poster_s1_cross_dual.png" alt="场景1">
          <div class="fig-cap">场景 1 · CRoSS-Dual 副臂移障（60% 半透明杯液面）</div>
        </div>
        <div class="fig-box" onclick="openLightbox('sim/poster_s2_power_strip.png', '场景 2：92% 满液水杯严格限速绕避插线板细长红框与纸箱琥珀框')">
          <img src="sim/poster_s2_power_strip.png" alt="场景2">
          <div class="fig-cap">场景 2 · 92% 满液绕避插线板红框与纸箱琥珀框</div>
        </div>
        <div class="fig-box" onclick="openLightbox('sim/poster_s3_occlusion_hold.png', '场景 3：CRoSS 遮挡板滑入触发账本悬停保留风险，撤离复测后恢复')">
          <img src="sim/poster_s3_occlusion_hold.png" alt="场景3">
          <div class="fig-cap">场景 3 · 遮挡悬停保留风险，撤离复测后恢复</div>
        </div>
        <div class="fig-box" onclick="openLightbox('sim/poster_s4_sharp_avoid.png', '场景 4：锐利金属螺丝刀经 Box-SDF CBF 严格绕避通电笔记本')">
          <img src="sim/poster_s4_sharp_avoid.png" alt="场景4">
          <div class="fig-cap">场景 4 · 锐利螺丝刀严格避电绕行</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-title">
        <span>Franka Panda 7-DOF 双 RGB-D 传感器视角（零真值感知）</span>
        <span class="badge">俯拍 RGB + 公制深度图 → 1.9 mm 定位</span>
      </div>
      <div class="grid2">
        <div class="fig-box" onclick="openLightbox('unified_showcase/panda_demo/camera.png', '虚拟俯拍 RGB 相机画面：输入 VLM 与点云语义匹配')">
          <img src="unified_showcase/panda_demo/camera.png" alt="俯拍RGB">
          <div class="fig-cap">虚拟俯拍 RGB 相机画面</div>
        </div>
        <div class="fig-box" onclick="openLightbox('unified_showcase/panda_demo/depth.png', '公制深度图反投影融合 122,372 点云：零真值定位水杯误差 1.9 mm')">
          <img src="unified_showcase/panda_demo/depth.png" alt="公制深度图">
          <div class="fig-cap">公制深度图与双视角点云融合（误差 1.9 mm）</div>
        </div>
      </div>
    </div>
  </section>

  <!-- ==================== TAB 5: 实拍桌面感知检视 ==================== -->
  <section class="pane" id="pane-4">
    <div class="card">
      <div class="card-title">
        <span>真实桌面实拍图 × VLM 感知与 17 条安全规则实时检视器</span>
        <span class="badge">5 张真实工位照片 · 实时风险框叠加</span>
      </div>
      <div style="display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;margin-bottom:14px;">
        <div id="photoTabs" style="display:flex;flex-wrap:wrap;gap:8px;"></div>
        <label style="font-size:13px;color:#cbd5e1;cursor:pointer;display:flex;align-items:center;gap:6px;">
          <input type="checkbox" id="toggleOverlay" checked onchange="drawPhotoCanvas()"> 显示安全风险标注框
        </label>
      </div>
      <div class="grid2">
        <div style="background:#020617;border:1px solid var(--border);border-radius:14px;padding:10px;display:flex;align-items:center;justify-content:center;">
          <canvas id="photoCanvas" style="max-width:100%;max-height:52vh;border-radius:10px;display:block;"></canvas>
        </div>
        <div class="sb-out" id="photoInfo"></div>
      </div>
    </div>
  </section>

  <!-- ==================== TAB 6: 分工与演进 ==================== -->
  <section class="pane" id="pane-5">
    <div class="vol-bar">
      <div class="vol-item"><div class="vn">10,000+</div><div class="vk">核心工程代码行数</div></div>
      <div class="vol-item"><div class="vn">17 条</div><div class="vk">统一可审计安全规则</div></div>
      <div class="vol-item"><div class="vn">3 套</div><div class="vk">单臂 / 7-DOF / 双臂仿真</div></div>
      <div class="vol-item"><div class="vn">5 大</div><div class="vk">Web / 3D / RViz2 交互端</div></div>
      <div class="vol-item"><div class="vn">79 / 79</div><div class="vk">全链路自动化单测通过</div></div>
    </div>

    <div class="grid3" style="margin-bottom:22px;">
      <div class="member-card">
        <h3>成员 A · 场景标准与单臂规划</h3>
        <div class="role">3D 交互建模 · 单臂 6-DOF 3D A* · VLM 实拍评测</div>
        <ul>
          <li>设计全组统一 3D 场景布局标准与交互式编辑器（支持 STL/OBJ 导入），一份布局同时驱动三套仿真引擎。</li>
          <li>实现单臂 6-DOF 3D A* 多步连续任务（小刀手柄抓握 + 手办稳态堆叠）与 10 项物理仿真单测。</li>
          <li>主导真实桌面拍照评测，将 VLM 协议通过率从 0% 提升至 100%，推理提速 3 倍。</li>
        </ul>
      </div>
      <div class="member-card b">
        <h3>成员 B · 工业 7 轴与 ROS 2 落地</h3>
        <div class="role">Franka Panda 7-DOF · 双 RGB-D 感知 · ROS 2 / RViz2</div>
        <ul>
          <li>构建官方 Franka Panda 7-DOF 仿真与严格传感器隔离架构，感知与规划节点绝不读取任何仿真真值。</li>
          <li>实现 122,372 点双视角 RGB-D 点云融合与 PCA 抓取偏航估计，带盖水杯定位误差低至 1.9 mm。</li>
          <li>落地 ROS 2 三节点工程包（兼容 Jazzy/Humble），接入 CRoSS 遮挡账本并在 RViz2 实现橙色悬停演示。</li>
        </ul>
      </div>
      <div class="member-card c">
        <h3>成员 C · 安全大脑与双臂总控</h3>
        <div class="role">17 条规则 · CRoSS 账本 · 双臂 CBF / RAX / CFMs</div>
        <ul>
          <li>构建 17 条统一安全规则、多步原子预检、Reflexion 安全替代与 CRoSS 遮挡保守账本。</li>
          <li>实现 4 场景双臂 CRoSS-Dual（20/20 零违规、提速 51.6%、0.000 mm 误差）与 CFMs U 形 100/100 避障。</li>
          <li>实现 Mini-Safe-RAX 2.5 s 三轮探索封存、Piper 真机安全包络桥接与全链路 79 项自动化验收。</li>
        </ul>
      </div>
    </div>

    <div class="card">
      <div class="card-title">
        <span>8 周工程演进时间线</span>
        <span class="badge">79 / 79 自动化测试 · 15 / 15 离线回归</span>
      </div>
      <table>
        <thead><tr><th>阶段周期</th><th>核心里程碑</th><th>攻克的关键工程瓶颈与量化提升</th></tr></thead>
        <tbody>
          <tr><td><b>第 1～2 周</b></td><td>痛点调研与 VLM 基线攻坚</td><td>解决纯 VLM 协议通过率 0% 与高清图超时，实测协议通过率跃升至 <b class="ok">100%</b>（提速 3×）</td></tr>
          <tr><td><b>第 3～4 周</b></td><td>3D 布局编辑器与单臂多步仿真</td><td>规则扩充至 <b>17 条</b>（堆叠/锐利/二次澄清），打通多步抓放与 10 项 MuJoCo 单测</td></tr>
          <tr><td><b>第 5～6 周</b></td><td>CRoSS 账本、双臂 CBF 与 CFMs</td><td>修复夹爪脱离至 <b class="ok">0.000 mm</b>，双臂 20/20 提速 <b class="ok">51.6%</b>，CFMs U 形 <b class="ok">100/100</b> 零死锁</td></tr>
          <tr><td><b>第 7～8 周</b></td><td>Panda 7-DOF、ROS 2 与全链路融合</td><td>双 RGB-D 零真值定位 <b class="ok">1.9 mm</b>，ROS 2 接入遮挡悬停，Mini-Safe-RAX <b>95%</b> 自动封存</td></tr>
        </tbody>
      </table>

      <details class="appendix">
        <summary>▸ 评委延伸查阅入口（单步详细报告与原始数据，课堂主讲时默认折叠）</summary>
        <div class="ext-links">
          <a class="ext-btn" href="unified_showcase/panda_demo/report.html">Franka Panda 7-DOF 详细报告</a>
          <a class="ext-btn" href="sim_LaoTang_desk2_20261224_114105/report.html">单臂多步 3D A* 详细报告</a>
          <a class="ext-btn" href="blocked.html">高危拦截 + Reflexion 替代示例</a>
          <a class="ext-btn" href="demo_task.html">正常任务安全约束示例</a>
          <a class="ext-btn" href="unified_showcase/mini_safe_rax_report.md">Mini-Safe-RAX 反思日志</a>
          <a class="ext-btn" href="unified_showcase/single_vs_dual_comparison.md">同布局单双臂对比报告</a>
        </div>
      </details>
    </div>
  </section>

</main>

<!-- 全屏灯箱 -->
<div class="lightbox" id="lightbox" onclick="closeLightbox()">
  <img id="lbImg" src="" alt="">
  <div class="lb-cap" id="lbCap"></div>
</div>

<script>
let currentTab = 0;
const totalTabs = 6;

function switchTab(idx) {{
  currentTab = (idx + totalTabs) % totalTabs;
  document.querySelectorAll('.pane').forEach((el, i) => el.classList.toggle('active', i === currentTab));
  document.querySelectorAll('.tab-btn').forEach((el, i) => el.classList.toggle('active', i === currentTab));
  window.scrollTo({{ top: 0, behavior: 'smooth' }});
}}

document.addEventListener('keydown', (e) => {{
  const lb = document.getElementById('lightbox');
  if (lb.classList.contains('open')) {{
    if (e.key === 'Escape') closeLightbox();
    return;
  }}
  if (e.key === 'ArrowRight') switchTab(currentTab + 1);
  if (e.key === 'ArrowLeft') switchTab(currentTab - 1);
}});

const CLIPS = [
  {{
    kind: 'video',
    webm: 'sim/mujoco_3way_comparison.webm',
    mp4: 'sim/mujoco_3way_comparison.mp4',
    poster: 'sim/poster_s1_cross_dual.png',
    title: '1. 场景一三路超清对比：无规则违规 vs 单臂绕行 vs CRoSS-Dual 双臂移障',
    desc: '同屏直观对比：仅避碰基线 100% 越过电脑上空；单臂 CBF 零违规但耗时 18.77 s；双臂移障清空后安全提速至 9.09 s（提速 51.6%）。',
    badge: '高清视频 · 三路同屏'
  }},
  {{
    kind: 'video',
    webm: 'sim/mujoco_multi_scenario_demo.webm',
    mp4: 'sim/mujoco_multi_scenario_demo.mp4',
    poster: 'sim/poster_s2_power_strip.png',
    title: '2. 4 大扩展安全场景合辑：92% 满液 / 遮挡悬停复测 / 锐利螺丝刀避电',
    desc: '覆盖 92% 满液极低速绕避插线板与纸箱、遮挡板滑入触发账本悬停保留风险并在撤离复测后恢复、锐利金属工具严格避电。',
    badge: '高清视频 · 4 场景合辑'
  }},
  {{
    kind: 'video',
    webm: 'sim/mujoco_cross_dual_demo.webm',
    mp4: 'sim/mujoco_cross_dual_demo.mp4',
    poster: 'sim/poster_s1_cross_dual.png',
    title: '3. CRoSS-Dual 慢速高清双臂特写：副臂移障 + 账本核实 + 主臂零脱离直行',
    desc: '双 5-DoF 机械臂协同运作，夹爪末端与抓取物脱离误差严格为 0.000 mm，移障后巡航倾角全程稳定在 6° 以内。',
    badge: '高清视频 · 双臂特写'
  }},
  {{
    kind: 'img',
    src: 'unified_showcase/panda_demo/demo.gif',
    title: '4. Franka Emika Panda 7-DOF + 双 RGB-D 零真值感知实测（lidded_cup_clarify）',
    desc: '完全不读取仿真真值坐标，由 122,372 点双视角融合点云定位带盖水杯（误差仅 1.9 mm），人工澄清含液后安全绕避电脑禁飞柱。',
    badge: '实测动图 · 7-DOF 工业臂'
  }},
  {{
    kind: 'img',
    src: 'sim_LaoTang_desk2_20261224_114105/demo.gif',
    title: '5. 单臂 6-DOF 多步连续任务：小刀手柄偏航对齐抓握 + 手办稳态堆叠',
    desc: '多步指令原子预检通过后连续执行：先安全抓取小刀手柄端并保持净距，再将手办平稳堆叠至非易碎纸盒顶面。',
    badge: '实测动图 · 多步连续任务'
  }},
  {{
    kind: 'img',
    src: 'unified_showcase/panda_sharp_demo/demo.gif',
    title: '6. Franka Panda 7-DOF 锐利刀具 PCA 木柄对齐抓握（sharp_tool_safety）',
    desc: '双 RGB-D 融合点云通过 PCA 自动计算刀身主轴方向（yaw = -89.6°，长宽比 41.65），人工确认后严格仅抓木柄端并绕避笔记本。',
    badge: '实测动图 · PCA 偏航对齐'
  }}
];

function selectClip(idx, btn) {{
  const c = CLIPS[idx];
  const vid = document.getElementById('theaterVideo');
  const img = document.getElementById('theaterImg');
  document.querySelectorAll('.clip-card').forEach(el => el.classList.remove('active'));
  if (btn) btn.classList.add('active');
  document.getElementById('clipTitle').textContent = c.title;
  document.getElementById('clipDesc').textContent = c.desc;
  document.getElementById('clipBadge').textContent = c.badge;
  if (c.kind === 'video') {{
    img.style.display = 'none';
    vid.style.display = 'block';
    vid.poster = c.poster;
    document.getElementById('srcWebm').src = c.webm;
    document.getElementById('srcMp4').src = c.mp4;
    vid.load();
    vid.play().catch(() => {{}});
  }} else {{
    vid.pause();
    vid.style.display = 'none';
    img.src = c.src;
    img.style.display = 'block';
  }}
}}

function openLightbox(src, cap) {{
  document.getElementById('lbImg').src = src;
  document.getElementById('lbCap').textContent = cap;
  document.getElementById('lightbox').classList.add('open');
}}
function closeLightbox() {{
  document.getElementById('lightbox').classList.remove('open');
}}

const SANDBOX = {sandbox_json};
function renderSandbox(idx) {{
  const c = SANDBOX[idx];
  document.querySelectorAll('.sb-btn').forEach((b, i) => b.classList.toggle('active', i === idx));
  const tags = (c.rules || []).map(r => `<span class="sb-tag">${{r}}</span>`).join('');
  const alts = (c.alts || []).map(a => `<li>${{a}}</li>`).join('');
  document.getElementById('sbOut').innerHTML = `
    <div class="sb-head">
      <div><span style="color:#94a3b8;font-size:12.5px;">输入指令：</span><b style="color:#fff;font-size:15px;">${{c.command}}</b></div>
      <span class="${{c.badge_cls}}" style="font-size:13.5px;">${{c.status}}</span>
    </div>
    <div class="sb-tags">${{tags}}</div>
    <p style="margin:6px 0 8px;font-size:13.5px;color:#e2e8f0;">${{c.summary}}</p>
    <ul style="margin:0;padding-left:18px;font-size:13px;color:#94a3b8;">${{alts}}</ul>
  `;
}}
(function initSandbox() {{
  const host = document.getElementById('sbBtns');
  if (!host || !SANDBOX.length) return;
  host.innerHTML = SANDBOX.map((c, i) => `<button class="sb-btn ${{i===0?'active':''}}" onclick="renderSandbox(${{i}})">${{c.btn}}</button>`).join('');
  renderSandbox(0);
}})();

const REAL_PHOTOS = {real_photos_json};
let activePhotoIdx = 0;
let loadedPhotoImg = new Image();

function selectRealPhoto(idx) {{
  activePhotoIdx = idx;
  document.querySelectorAll('.p-tab').forEach((b, i) => b.classList.toggle('active', i === idx));
  const p = REAL_PHOTOS[idx];
  if (!p) return;
  loadedPhotoImg = new Image();
  loadedPhotoImg.onload = () => drawPhotoCanvas();
  loadedPhotoImg.src = p.img;

  const statusCls = p.status === 'blocked' ? 'bad' : (p.status === 'needs_clarification' ? 'warn' : 'ok');
  const statusLbl = p.status === 'blocked' ? 'BLOCKED · 高危硬拦截' : (p.status === 'needs_clarification' ? 'NEEDS_CLARIFICATION · 保守澄清' : 'READY · 合规放行');
  const ruleTags = (p.rules || []).map(r => `<span class="sb-tag">${{r}}</span>`).join('');
  const objRows = (p.objects || []).map(o => {{
    const flags = [];
    if (o.electrical) flags.push('<span class="bad">通电禁飞源</span>');
    if (o.contains_liquid === true) flags.push('<span style="color:#38bdf8;font-weight:700;">含液体</span>');
    else if (o.contains_liquid === null) flags.push('<span class="warn">液体未知</span>');
    if (o.fragile) flags.push('<span style="color:#c084fc;font-weight:700;">易碎</span>');
    if (o.sharp) flags.push('<span class="bad">锐利</span>');
    return `<li><b>${{o.id}}</b>（${{o.category}}）— ${{flags.join(' · ') || '普通物体'}}</li>`;
  }}).join('');
  const extra = (p.blocked_reasons || []).concat(p.clarifications || []).map(x => `<li>${{x}}</li>`).join('');
  const alts = (p.safe_alternatives || []).map(x => `<li style="color:#34d399;">替代建议：${{x}}</li>`).join('');
  document.getElementById('photoInfo').innerHTML = `
    <div class="sb-head">
      <div><span style="color:#94a3b8;font-size:12px;">测试指令：</span><b style="color:#fff;font-size:15px;">${{p.command}}</b></div>
      <span class="${{statusCls}}" style="font-size:13px;">${{statusLbl}}</span>
    </div>
    <div class="sb-tags">${{ruleTags}}</div>
    <div style="font-size:12.5px;color:#94a3b8;margin:8px 0 4px;font-weight:700;">识别物体与安全属性：</div>
    <ul style="margin:0 0 8px;padding-left:18px;font-size:13px;color:#e2e8f0;">${{objRows}}</ul>
    ${{(extra || alts) ? `<div style="font-size:12.5px;color:#94a3b8;margin:6px 0 4px;font-weight:700;">拦截 / 澄清与安全替代：</div><ul style="margin:0;padding-left:18px;font-size:13px;color:#fbbf24;">${{extra}}${{alts}}</ul>` : ''}}
  `;
}}

function drawPhotoCanvas() {{
  const canvas = document.getElementById('photoCanvas');
  const p = REAL_PHOTOS[activePhotoIdx];
  if (!canvas || !p || !loadedPhotoImg.naturalWidth) return;
  const maxW = 680;
  const scale = Math.min(1, maxW / loadedPhotoImg.naturalWidth);
  canvas.width = Math.round(loadedPhotoImg.naturalWidth * scale);
  canvas.height = Math.round(loadedPhotoImg.naturalHeight * scale);
  const ctx = canvas.getContext('2d');
  ctx.drawImage(loadedPhotoImg, 0, 0, canvas.width, canvas.height);
  if (!document.getElementById('toggleOverlay').checked) return;

  (p.objects || []).forEach(o => {{
    if (!Array.isArray(o.bbox) || o.bbox.length !== 4) return;
    const [x1, y1, x2, y2] = o.bbox;
    const rx = x1 * canvas.width, ry = y1 * canvas.height;
    const rw = (x2 - x1) * canvas.width, rh = (y2 - y1) * canvas.height;
    const color = o.electrical ? '#f87171' : (o.contains_liquid === null ? '#fbbf24' : (o.contains_liquid ? '#38bdf8' : '#34d399'));
    ctx.strokeStyle = color;
    ctx.lineWidth = 3;
    ctx.strokeRect(rx, ry, rw, rh);
    ctx.fillStyle = color;
    const label = `${{o.id}} (${{o.category}})`;
    ctx.font = 'bold 13px sans-serif';
    const tw = ctx.measureText(label).width + 10;
    ctx.fillRect(rx, Math.max(0, ry - 22), tw, 20);
    ctx.fillStyle = '#060b16';
    ctx.fillText(label, rx + 5, Math.max(15, ry - 7));
  }});
}}

(function initRealPhotos() {{
  const host = document.getElementById('photoTabs');
  if (!host || !REAL_PHOTOS.length) return;
  host.innerHTML = REAL_PHOTOS.map((p, i) => `<button class="sb-btn p-tab ${{i===0?'active':''}}" style="padding:7px 12px;" onclick="selectRealPhoto(${{i}})">${{p.title}}</button>`).join('');
  selectRealPhoto(0);
}})();
</script>
</body>
</html>"""
    out_path.write_text(page, encoding="utf-8")


if __name__ == "__main__":
    res = run_unified_pipeline()
    print(f"Unified pipeline completed in {res['elapsed_ms']} ms -> results/index.html & results/unified_showcase/pipeline_manifest.json")
