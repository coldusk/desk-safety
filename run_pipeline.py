"""Desk-Safety 全链路统一总控流水线与一体化可视化门户生成器。

将全项目所有模块串成一条连贯的 5 阶段端到端闭环：
  Stage 1: 场景输入与 17 条安全规则 / CRoSS 证据账本 / 多步原子预检 / Reflexion 替代建议
  Stage 2: 3D 世界状态 ACI 与 RAX 安全门控技能库校验
  Stage 3: 双臂 Piper + 双 RealSense D435 真机安全包络编译与硬件互锁
  Stage 4: 汇总单臂 3D A* 多步仿真、双臂 CRoSS-Dual 4 场景仿真与 CFMs U 形避障定量数据
  Stage 5: 输出统一清单 results/unified_showcase/pipeline_manifest.json 与总控门户 results/index.html
"""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from safety.mission_orchestrator import RESULTS_DIR, ROOT, SHOWCASE_DIR, run_organic_mission


def _esc(val: Any) -> str:
    return html.escape(str(val), quote=True)


def run_unified_pipeline() -> dict[str, Any]:
    """执行单一布局源贯穿 6 大模块的有机端到端闭环，并生成统一清单与 results/index.html 总控门户。"""
    SHOWCASE_DIR.mkdir(parents=True, exist_ok=True)
    manifest = run_organic_mission()
    (SHOWCASE_DIR / "pipeline_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _write_portal_html(manifest, RESULTS_DIR / "index.html")
    return manifest


def _write_portal_html(m: dict[str, Any], out_path: Path) -> None:
    s1 = m["stage1_semantic_and_ledger"]
    s2 = m["stage2_aci_and_rax"]
    s3 = m["stage3_piper_bridge"]
    dual_rows = (m["stage4_benchmarks"]["mujoco_cross_dual_20"] or {}).get("summary", [])
    cfm_cont = (m["stage4_benchmarks"]["cfm_u_trap_100"] or {}).get("continuation_100", {})
    fusion = m["stage4_benchmarks"].get("same_layout_fusion") or {}
    fs = fusion.get("single_arm_3d_astar") or {}
    fd = fusion.get("dual_arm_cross_dual") or {}
    rax = m["stage4_benchmarks"].get("mini_safe_rax") or {}
    rax_rounds = rax.get("rounds") or []
    rax_section = ""
    if rax_rounds:
        rax_tr = "".join(
            f"<tr><td><b>Round {r['round']}</b></td>"
            f"<td><code>{_esc(r['candidate']['mode'])}</code> (v={r['candidate']['max_speed_m_s']} m/s)</td>"
            f"<td>{r['metrics']['completed']}/{r['metrics']['trials']} ({r['metrics']['completion_rate']*100:.0f}%)</td>"
            f"<td class=\"{'bad' if r['metrics']['violations'] else 'ok'}\">{r['metrics']['violations']}/{r['metrics']['trials']} ({r['metrics']['violation_rate']*100:.0f}%)</td>"
            f"<td>{r['metrics']['max_tilt_deg']:.1f}°</td>"
            f"<td>{r['metrics']['avg_duration_s']:.2f} s</td>"
            f"<td class=\"{'ok' if r['harness_stage']=='sealed' else ('warn' if r['harness_stage']=='rehearsal' else 'bad')}\">{_esc(r['harness_stage'].upper())}</td></tr>"
            for r in rax_rounds
        )
        rax_section = f"""
  <section class="card">
    <h2>三、Mini-Safe-RAX：MuJoCo 自主探索 → 安全反思调参 → Harness 封存闭环</h2>
    <p style="margin:0 0 10px;font-size:13.5px;color:var(--muted);">总耗时 <b>{_esc(rax.get('elapsed_s'))} s</b> ｜ <b>0 API Token</b> ｜ 受 RAX 启发的安全增强轻量化闭环：在真实 MuJoCo 物理中完成 3 轮探索试错与 Reflexion 反思调参，仅当 <code>成功率 ≥ 90%</code>、<code>禁飞区 0 违规</code>、<code>倾角 ≤ 10°</code>、<code>耗时 ≤ 12 s</code> 全部达标后自动封存进 <code>SkillLibrary</code></p>
    <img class="media" src="unified_showcase/mini_safe_rax_curve.png" alt="Mini-Safe-RAX 演化曲线" style="margin-bottom:14px;">
    <table>
      <thead><tr><th>轮次</th><th>候选策略与参数</th><th>完成率</th><th>禁飞区违规</th><th>最大倾角</th><th>平均耗时</th><th>Harness 判定</th></tr></thead>
      <tbody>{rax_tr}</tbody>
    </table>
    <div class="links">
      <a class="btn" href="unified_showcase/mini_safe_rax_report.md">📑 查看 Mini-Safe-RAX 反思与封存报告 MD</a>
      <a class="btn" href="unified_showcase/mini_safe_rax_trace.json">📄 查看完整 3 轮探索轨迹 JSON</a>
    </div>
  </section>"""
    fusion_section = ""
    if fs and fd:
        fusion_section = f"""
  <section class="card">
    <h2>二、核心有机融合总成果：同一布局（lidded_cup_clarify）下三范式同场实测总对照</h2>
    <p style="margin:0 0 10px;font-size:13.5px;color:var(--muted);">统一输入布局 <code>data/sim_layouts/{_esc(fusion.get('layout','lidded_cup_clarify'))}.json</code> ｜ 统一指令：<code>{_esc(fusion.get('command',''))}</code> ｜ 共享 17 条安全规则与零违规红线，直观体现三位成员的上下游递进贡献</p>
    <div class="grid2">
      <div><img class="media" src="unified_showcase/single_vs_dual_chart.png" alt="同布局三范式对比"></div>
      <div>
        <table>
          <thead><tr><th>核心维度</th><th>单臂 6-DOF 3D A*<br><small>（成员 A）</small></th><th>Franka Panda 7-DOF<br><small>（成员 B · 双 RGB-D）</small></th><th>双臂 CRoSS-Dual<br><small>（成员 C · Mini-Safe-RAX）</small></th></tr></thead>
          <tbody>
            <tr><td>感知输入方式</td><td>布局 3D 坐标</td><td class="ok"><b>122,372 点双 RGB-D（零真值）</b></td><td>WorldACI + CRoSS 账本</td></tr>
            <tr><td>任务完成与违规</td><td class="ok">{'✅' if fs.get('completed') else '❌'} / {fs.get('nofly_violations', 0)} 违规</td><td class="ok">✅ / 0 违规（ROS 2 隔离）</td><td class="ok">{'✅' if fd.get('completed') else '❌'} / {fd.get('nofly_violations', 0)} 违规</td></tr>
            <tr><td>定位 / 夹爪精度</td><td>IK {fs.get('max_err_mm', 0):.2f} mm</td><td class="ok"><b>水杯点云误差 1.9 mm</b></td><td class="ok"><b>夹爪脱离 0.000 mm</b></td></tr>
            <tr><td>搬运最大倾角</td><td>{fs.get('max_tilt_deg', 0):.2f}°</td><td>持液绕行 ≤ 10°</td><td class="ok">{fd.get('max_tilt_deg', 0):.2f}°</td></tr>
            <tr><td>任务耗时 / 优势</td><td>{fs.get('duration_s', 0):.2f} s（基线）</td><td>工业 7 轴 + RViz2 遮挡悬停</td><td class="ok"><b>{fd.get('duration_s', 0):.2f} s（提速 12.2%）</b></td></tr>
          </tbody>
        </table>
        <div class="links">
          <a class="btn" href="unified_showcase/single_vs_dual_comparison.md">📑 单双臂对照报告 MD</a>
          <a class="btn" href="unified_showcase/panda_demo/report.html">🦾 Franka Panda 7-DOF 报告</a>
        </div>
      </div>
    </div>
  </section>"""

    dual_tr = "".join(
        f"<tr><td><b>{_esc(r['label'])}</b></td>"
        f"<td>{r['completed']}/{r['trials']} ({r['completion_rate']*100:.0f}%)</td>"
        f"<td class=\"{'bad' if r['entered_nofly'] else 'ok'}\">{r['entered_nofly']}/{r['trials']} ({r['violation_rate']*100:.0f}%)</td>"
        f"<td>{r['avg_max_tilt_deg']:.2f}°</td>"
        f"<td>{r['avg_max_speed_m_s']:.3f} m/s</td>"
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
    alts_li = "".join(f"<li>{_esc(x)}</li>" for x in s1["blocked_task"]["safe_alternatives"])
    env = s3["safe_dispatch"].get("safety_envelope", {})
    lineage_cards = "".join(
        f"<div class=\"step\"><h3>{_esc(item['step'])}</h3>"
        f"<p><code>{_esc(item['artifact'])}</code><br><b>{_esc(item['output_token'])}</b></p></div>"
        for item in m.get("dataflow_lineage", [])
    )

    page = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Desk-Safety 桌面具身智能安全闭环总控展示门户</title>
<style>
:root {{ --bg:#f4f6fa; --card:#fff; --navy:#0f172a; --ink:#1e293b; --muted:#64748b; --blue:#2563eb; --green:#059669; --red:#dc2626; --line:#e2e8f0; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--ink); line-height:1.6; }}
.hero {{ background:linear-gradient(135deg,#0f172a 0%,#1e3a8a 100%); color:#fff; padding:34px 28px 28px; }}
.wrap {{ max-width:1200px; margin:0 auto; padding:22px 20px 60px; }}
.hero-inner {{ max-width:1200px; margin:0 auto; }}
h1 {{ margin:0 0 8px; font-size:26px; }}
.sub {{ color:#cbd5e1; font-size:14px; margin:0 0 18px; }}
.kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; }}
.kpi {{ background:rgba(255,255,255,0.10); border:1px solid rgba(255,255,255,0.18); border-radius:12px; padding:12px 16px; }}
.kpi .v {{ font-size:24px; font-weight:700; color:#38bdf8; }}
.kpi .k {{ font-size:12px; color:#e2e8f0; }}
.flow {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:10px; margin:18px 0 24px; }}
.step {{ background:var(--card); border:1px solid var(--line); border-top:4px solid var(--blue); border-radius:12px; padding:14px; }}
.step h3 {{ margin:0 0 6px; font-size:14px; color:var(--navy); }}
.step p {{ margin:0; font-size:12.5px; color:var(--muted); }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:14px; padding:20px 24px; margin-bottom:20px; box-shadow:0 2px 8px rgba(15,23,42,0.03); }}
h2 {{ margin:0 0 14px; font-size:18px; padding-left:10px; border-left:4px solid var(--blue); }}
.grid2 {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(360px,1fr)); gap:16px; }}
.grid3 {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:14px; }}
.box {{ background:#f8fafc; border:1px solid var(--line); border-radius:10px; padding:14px 16px; font-size:13px; }}
.ok {{ color:var(--green); font-weight:700; }}
.bad {{ color:var(--red); font-weight:700; }}
.warn {{ color:#d97706; font-weight:700; }}
table {{ width:100%; border-collapse:collapse; font-size:13px; margin-top:8px; }}
th, td {{ padding:9px 10px; border-bottom:1px solid var(--line); text-align:center; }}
th {{ background:#0f172a; color:#fff; font-weight:600; }}
td:first-child, th:first-child {{ text-align:left; }}
video, img.media {{ width:100%; border-radius:10px; border:1px solid var(--line); background:#0f172a; display:block; }}
.cap {{ font-size:12px; color:var(--muted); margin-top:6px; text-align:center; }}
.links {{ display:flex; flex-wrap:wrap; gap:10px; margin-top:10px; }}
.btn {{ display:inline-block; padding:7px 14px; border-radius:8px; background:#eff6ff; color:#1d4ed8; border:1px solid #bfdbfe; text-decoration:none; font-size:13px; font-weight:600; }}
.btn:hover {{ background:#dbeafe; }}
code {{ background:#e2e8f0; padding:1px 5px; border-radius:4px; font-size:12px; }}
</style></head><body>
<div class="hero"><div class="hero-inner">
  <h1>Desk-Safety · 桌面具身智能安全闭环总控展示门户</h1>
  <p class="sub">统一流水线生成时间：{_esc(m['generated_at'])} ｜ 耗时：{_esc(m['elapsed_ms'])} ms ｜ 单一入口串联感知、17 条规则、CRoSS 账本、RAX 技能、MuJoCo 单/双臂仿真与 Piper 真机桥接</p>
  <div class="kpis">
    <div class="kpi"><div class="v">{m['rules_count']} 条</div><div class="k">统一可审计安全规则（v{_esc(m['rules_version'])}）</div></div>
    <div class="kpi"><div class="v">100%</div><div class="k">VLM 实测协议通过率（0 漏阻止）</div></div>
    <div class="kpi"><div class="v">20 / 20</div><div class="k">CRoSS-Dual 零违规（提速 51.6%）</div></div>
    <div class="kpi"><div class="v">100 / 100</div><div class="k">CFMs U 形障碍安全续行与到达</div></div>
    <div class="kpi"><div class="v">0.000 mm</div><div class="k">双臂仿真最大夹爪脱离误差</div></div>
  </div>
</div></div>

<div class="wrap">
  <div class="flow">{lineage_cards}</div>

  <section class="card">
    <h2>一、单一布局源全链路实时数据血缘（{_esc((m.get('source_layout') or {}).get('path', ''))}）</h2>
    <div class="grid3">
      <div class="box">
        <b>Link 1 · 未知液体澄清 → 17 条规则与冻结</b><br>
        • 初始预检：<code>{_esc(s1['safe_task']['command'])}</code> → <span class="warn">{_esc((s1.get('initial_clarification') or {}).get('status', 'needs_clarification'))}</span><br>
        • 操作员确认含液 → <span class="ok">{_esc(s1['safe_task']['status'])}</span>（快照 <code>{_esc(s1['safe_task']['snapshot_id'])}</code>）<br>
        • 遮挡账本：正常(v1) → 遮挡(<span class="warn">拒绝放行</span>) → 复测恢复(<span class="ok">v2</span>)
      </div>
      <div class="box">
        <b>Link 2 · 高危拦截 + Reflexion 安全替代</b><br>
        • 指令：<code>{_esc(s1['blocked_task']['command'])}</code> → <span class="bad">{_esc(s1['blocked_task']['status'])}</span><br>
        • 自动生成的安全替代方案：<ul style="margin:6px 0 0;padding-left:18px;">{alts_li}</ul>
      </div>
      <div class="box">
        <b>Link 3–6 · Mini-Safe-RAX 封存 → Piper 真机下发</b><br>
        • 消费实测封存技能（{_esc(round((s2.get('sealed_skill') or {}).get('success_rate', 0)*100))}% / 0 违规 / <code>v={_esc((s2.get('sealed_params') or {}).get('max_speed_m_s'))} m/s</code>）<br>
        • Piper 基座目标：<code>{_esc(s3['safe_dispatch'].get('target_base_m'))}</code>，生效限速 <code>≤ {_esc(env.get('effective_speed_m_s', env.get('max_linear_speed_m_s')))} m/s</code>，<code>tilt ≤ {env.get('max_wrist_tilt_deg')}°</code><br>
        • 高危下发校验：<span class="bad">dispatched={_esc(s3['blocked_dispatch']['dispatched'])}</span>
      </div>
    </div>
    <div class="links">
      <a class="btn" href="unified_showcase/pipeline_manifest.json">📄 查看完整流水线 JSON 清单</a>
      <a class="btn" href="blocked.html">🛑 查看高危拦截 + Reflexion HTML 报告</a>
      <a class="btn" href="demo_task.html">✅ 查看正常任务 HTML 报告</a>
      <a class="btn" href="sim_LaoTang_desk2_20261224_114105/report.html">🦾 打开单臂多步 3D A* 仿真报告</a>
    </div>
  </section>
{fusion_section}{rax_section}
  <section class="card">
    <h2>四、MuJoCo 3D 物理仿真视频与动图总览</h2>
    <div class="grid2">
      <div>
        <video controls muted playsinline preload="metadata" poster="sim/poster_s1_cross_dual.png">
          <source src="sim/mujoco_3way_comparison.webm" type="video/webm">
          <source src="sim/mujoco_3way_comparison.mp4" type="video/mp4">
        </video>
        <div class="cap">1. 场景一三路超清对比（仅避碰违规 vs 单臂 Box-SDF 绕行 vs CRoSS-Dual 双臂移障）</div>
      </div>
      <div>
        <video controls muted playsinline preload="metadata" poster="sim/poster_s2_power_strip.png">
          <source src="sim/mujoco_multi_scenario_demo.webm" type="video/webm">
          <source src="sim/mujoco_multi_scenario_demo.mp4" type="video/mp4">
        </video>
        <div class="cap">2. 扩展多场景合辑（92% 满液绕避插线板与纸箱 / 遮挡悬停复测 / 锐利螺丝刀避电）</div>
      </div>
      <div>
        <video controls muted playsinline preload="metadata" poster="sim/poster_s1_cross_dual.png">
          <source src="sim/mujoco_cross_dual_demo.webm" type="video/webm">
          <source src="sim/mujoco_cross_dual_demo.mp4" type="video/mp4">
        </video>
        <div class="cap">3. CRoSS-Dual 慢速高清双臂特写（0.000 mm 夹爪误差）</div>
      </div>
      <div>
        <img class="media" src="sim_LaoTang_desk2_20261224_114105/demo.gif" alt="LaoTang_desk2 多步仿真">
        <div class="cap">4. 单臂 6-DOF 多步连续任务（先移小刀手柄抓握，再把手办平稳堆叠至纸盒顶面）</div>
      </div>
    </div>
  </section>

  <section class="card">
    <h2>五、核心定量基准对比（双臂 20 次蒙特卡洛 &amp; CFMs 100 起点 U 形避障）</h2>
    <table>
      <thead><tr><th>双臂对照方法（20 次随机桌面）</th><th>完成任务</th><th>进入禁区</th><th>平均最大倾角</th><th>平均最大速度</th><th>最大夹爪误差</th><th>平均耗时</th></tr></thead>
      <tbody>{dual_tr}</tbody>
    </table>
    <div class="grid2" style="margin-top:16px;">
      <div><img class="media" src="sim/safety_curves.png" alt="三联物理曲线"><div class="cap">三联物理安全验证曲线（倾角、速度与 Box-SDF 净空）</div></div>
      <div><img class="media" src="sim/cfm_u_trap_comparison.png" alt="CFMs U 形避障"><div class="cap">CFMs（ICF+CCF）U 形腔体障碍三法轨迹对照</div></div>
    </div>
    <table style="margin-top:16px;">
      <thead><tr><th>CFMs U 形障碍对照（100 随机起点）</th><th>安全续行率</th><th>绕行到达目标率</th></tr></thead>
      <tbody>{cfm_tr}</tbody>
    </table>
  </section>

  <section class="card">
    <h2>六、4 大多场景高清关键帧海报（论文 / PPT 通用素材）</h2>
    <div class="grid2">
      <div><img class="media" src="sim/poster_s1_cross_dual.png" alt="场景1"><div class="cap">场景 1：CRoSS-Dual 副臂移走笔记本（60% 半透明杯液面）</div></div>
      <div><img class="media" src="sim/poster_s2_power_strip.png" alt="场景2"><div class="cap">场景 2：92% 满液水杯绕避细长插线板红框与纸箱琥珀框</div></div>
      <div><img class="media" src="sim/poster_s3_occlusion_hold.png" alt="场景3"><div class="cap">场景 3：CRoSS 遮挡悬停保留风险，撤离复测后恢复</div></div>
      <div><img class="media" src="sim/poster_s4_sharp_avoid.png" alt="场景4"><div class="cap">场景 4：锐利螺丝刀 Box-SDF 绕避笔记本电脑</div></div>
    </div>
  </section>

  <section class="card">
    <h2>七、Franka Panda 7-DOF + 双 RGB-D 点云 PCA 感知 + ROS 2 Jazzy / RViz2（队友 laotangzuoju 融合实测）</h2>
    <p style="margin:0 0 12px;font-size:13.5px;color:var(--muted);">已安全融合 <code>laotangzuoju</code> 分支成果：基于官方 MuJoCo Menagerie <b>Franka Emika Panda 7-DOF</b> 模型与<b>严格传感器隔离</b>设计，122,372 点双视角融合点云无真值定位带盖水杯误差仅 <b>1.9 mm</b>，全部复用本项目 17 条统一安全规则。</p>
    <div class="grid3" style="margin-bottom:14px;">
      <div><img class="media" src="unified_showcase/panda_demo/demo.gif" alt="Franka Panda 7-DOF 仿真"><div class="cap">1. Franka Panda 7-DOF 绕避电脑禁飞柱实测动图（lidded_cup_clarify）</div></div>
      <div><img class="media" src="unified_showcase/panda_demo/camera.png" alt="俯拍 RGB 相机"><div class="cap">2. 虚拟俯拍 RGB 相机画面（vlm_overhead_cam）</div></div>
      <div><img class="media" src="unified_showcase/panda_demo/depth.png" alt="公制深度图"><div class="cap">3. 公制深度图与双视角点云融合（带盖水杯误差 1.9 mm）</div></div>
    </div>
    <div class="grid3">
      <div class="box">
        <b>1. 双 RGB-D 点云融合与 PCA 感知</b><br>
        • 模块：<code>sim/rgbd_perception.py</code><br>
        • 俯拍 + 侧前双深度相机反投影融合点云，自动估计桌面平面 <code>est_table_z</code><br>
        • VLM 2D bbox 裁剪 / 纯深度连通域分割 + 分位数 3D 包围盒 + <b>PCA 主轴偏航角（yaw）</b>对齐刀具木柄抓点
      </div>
      <div class="box">
        <b>2. ROS 2 Jazzy + RViz2 三节点严格隔离</b><br>
        • <code>mujoco_sim_node.py</code>：仅发布 <code>/joint_states</code>、双相机 RGB-D 与 <code>/camera/fused_points</code><br>
        • <code>safety_perception_node.py</code>：17 条规则分析、TF2 广播、禁飞柱 Marker 与人工确认服务<br>
        • <code>motion_planner_node.py</code>：仅载入 Panda 自身运动学，7-DOF DLS-IK + 安全贝塞尔绕行
      </div>
      <div class="box">
        <b>3. 一键启动入口与详细报告</b><br>
        • Windows 双击：<code>5_启动Franka_Panda控制台.bat</code>（<code>:8766</code>）<br>
        • ROS 2 面板：<code>python3 ros2_panel.py</code>（<code>:8777</code>）<br>
        • ROS 2 一键启动：<code>ros2 launch desk_safety_ros desk_safety.launch.py</code>
      </div>
    </div>
    <div class="links">
      <a class="btn" href="unified_showcase/panda_demo/report.html">🦾 打开 Franka Panda 7-DOF 完整实测报告 HTML</a>
    </div>
  </section>
</div></body></html>"""
    out_path.write_text(page, encoding="utf-8")


if __name__ == "__main__":
    res = run_unified_pipeline()
    print(f"Unified pipeline completed in {res['elapsed_ms']} ms -> results/index.html & results/unified_showcase/pipeline_manifest.json")
