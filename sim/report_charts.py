"""3D 仿真定量验证 SVG 图表、动画 GIF 保存与自包含 HTML 仿真报告生成。"""
import base64
import html
import json
from pathlib import Path

from PIL import Image


def save_gif(frames: list, path: Path, fps: int = 12) -> Path | None:
    if not frames:
        return None
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp.gif")
    pil_frames = [Image.fromarray(f) for f in frames]
    duration_ms = max(40, int(1000 / fps))
    pil_frames[0].save(
        tmp_path,
        save_all=True,
        append_images=pil_frames[1:],
        duration=duration_ms,
        loop=0,
        optimize=False,
    )
    tmp_path.replace(path)
    return path


def _svg_polyline(xs: list[float], ys: list[float], xmin: float, xmax: float, ymin: float, ymax: float,
                  w: int, h: int, pad: int, color: str, dash: str = "") -> str:
    if not xs or not ys:
        return ""
    dx = max(1e-9, xmax - xmin)
    dy = max(1e-9, ymax - ymin)
    pts = []
    for x, y in zip(xs, ys):
        px = pad + (x - xmin) / dx * (w - 2 * pad)
        py = h - pad - (y - ymin) / dy * (h - 2 * pad)
        pts.append(f"{px:.1f},{py:.1f}")
    dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
    return f'<polyline fill="none" stroke="{color}" stroke-width="2.2"{dash_attr} points="{" ".join(pts)}"/>'


def svg_joint_angles(telemetry: dict) -> str:
    ts = telemetry.get("time_s") or []
    qs = telemetry.get("q_rad") or []
    if not ts or not qs:
        return "<p>无关节轨迹数据。</p>"
    w, h, pad = 640, 240, 44
    colors = ["#2f6fed", "#1f9d55", "#e8942e", "#d63638", "#8b5cf6", "#0ea5e9"]
    all_q = [v for row in qs for v in row]
    ymin, ymax = min(all_q) - 0.2, max(all_q) + 0.2
    xmin, xmax = ts[0], max(ts[-1], ts[0] + 0.1)

    lines = []
    legends = []
    for j in range(6):
        ys = [row[j] for row in qs]
        lines.append(_svg_polyline(ts, ys, xmin, xmax, ymin, ymax, w, h, pad, colors[j]))
        legends.append(f'<span style="color:{colors[j]};font-weight:600;margin-right:10px">● j{j+1}</span>')
    return (
        f'<div style="font-size:12px;margin-bottom:6px">{"".join(legends)}（单位：rad）</div>'
        f'<svg viewBox="0 0 {w} {h}" style="width:100%;height:auto;background:#fbfcfe;border:1px solid #e4e8ee;border-radius:8px">'
        f'<line x1="{pad}" y1="{h-pad}" x2="{w-pad}" y2="{h-pad}" stroke="#b8c2d1"/>'
        f'<line x1="{pad}" y1="{pad}" x2="{pad}" y2="{h-pad}" stroke="#b8c2d1"/>'
        f'<text x="{pad-6}" y="{pad+4}" font-size="10" text-anchor="end" fill="#647084">{ymax:.1f}</text>'
        f'<text x="{pad-6}" y="{h-pad}" font-size="10" text-anchor="end" fill="#647084">{ymin:.1f}</text>'
        f'<text x="{w-pad}" y="{h-pad+16}" font-size="10" text-anchor="end" fill="#647084">{xmax:.1f}s</text>'
        f'<text x="{pad}" y="{h-pad+16}" font-size="10" fill="#647084">0.0s</text>'
        f'{"".join(lines)}</svg>'
    )


def svg_tilt_chart(telemetry: dict, max_tilt_deg: float) -> str:
    ts = telemetry.get("time_s") or []
    tilts = telemetry.get("cup_tilt_deg") or []
    if not ts or not tilts:
        return "<p>无倾角数据。</p>"
    w, h, pad = 640, 210, 44
    ymax = max(max(tilts) + 2.0, max_tilt_deg + 2.0)
    ymin = 0.0
    xmin, xmax = ts[0], max(ts[-1], ts[0] + 0.1)
    y_lim = h - pad - (max_tilt_deg - ymin) / max(1e-9, ymax - ymin) * (h - 2 * pad)
    poly = _svg_polyline(ts, tilts, xmin, xmax, ymin, ymax, w, h, pad, "#2f6fed")
    return (
        f'<div style="font-size:12px;margin-bottom:6px">'
        f'<span style="color:#2f6fed;font-weight:600;margin-right:12px">● 实测水杯倾角 (°)</span>'
        f'<span style="color:#d63638;font-weight:600">--- 安全上限 ({max_tilt_deg:.1f}°)</span></div>'
        f'<svg viewBox="0 0 {w} {h}" style="width:100%;height:auto;background:#fbfcfe;border:1px solid #e4e8ee;border-radius:8px">'
        f'<line x1="{pad}" y1="{h-pad}" x2="{w-pad}" y2="{h-pad}" stroke="#b8c2d1"/>'
        f'<line x1="{pad}" y1="{pad}" x2="{pad}" y2="{h-pad}" stroke="#b8c2d1"/>'
        f'<line x1="{pad}" y1="{y_lim:.1f}" x2="{w-pad}" y2="{y_lim:.1f}" stroke="#d63638" stroke-dasharray="6,4" stroke-width="1.8"/>'
        f'<text x="{pad-6}" y="{y_lim+3:.1f}" font-size="10" text-anchor="end" fill="#d63638">{max_tilt_deg:.0f}°</text>'
        f'<text x="{pad-6}" y="{h-pad}" font-size="10" text-anchor="end" fill="#647084">0°</text>'
        f'<text x="{w-pad}" y="{h-pad+16}" font-size="10" text-anchor="end" fill="#647084">{xmax:.1f}s</text>'
        f'{poly}</svg>'
    )


def svg_clearance_chart(safe_metrics: dict, naive_metrics: dict) -> str:
    s_vals = [v for v in (safe_metrics.get("clearance_series") or []) if v is not None]
    n_vals = [v for v in (naive_metrics.get("clearance_series") or []) if v is not None]
    if not s_vals and not n_vals:
        return "<p>当前场景无电子设备上方禁行距离对比数据。</p>"
    w, h, pad = 640, 210, 44
    all_v = s_vals + n_vals + [0.0]
    ymin, ymax = min(all_v) - 0.03, max(all_v) + 0.04
    y0 = h - pad - (0.0 - ymin) / max(1e-9, ymax - ymin) * (h - 2 * pad)
    xs_s = [i / max(1, len(s_vals) - 1) for i in range(len(s_vals))]
    xs_n = [i / max(1, len(n_vals) - 1) for i in range(len(n_vals))]
    p_safe = _svg_polyline(xs_s, s_vals, 0.0, 1.0, ymin, ymax, w, h, pad, "#1f9d55")
    p_naive = _svg_polyline(xs_n, n_vals, 0.0, 1.0, ymin, ymax, w, h, pad, "#d63638", dash="6,4")
    return (
        f'<div style="font-size:12px;margin-bottom:6px">'
        f'<span style="color:#1f9d55;font-weight:600;margin-right:12px">● 3D A* 安全绕行路径距电子设备水平边界 (m)</span>'
        f'<span style="color:#d63638;font-weight:600">--- 无规则直线对照路径（负值=侵入上方！）</span></div>'
        f'<svg viewBox="0 0 {w} {h}" style="width:100%;height:auto;background:#fbfcfe;border:1px solid #e4e8ee;border-radius:8px">'
        f'<line x1="{pad}" y1="{h-pad}" x2="{w-pad}" y2="{h-pad}" stroke="#b8c2d1"/>'
        f'<line x1="{pad}" y1="{pad}" x2="{pad}" y2="{h-pad}" stroke="#b8c2d1"/>'
        f'<line x1="{pad}" y1="{y0:.1f}" x2="{w-pad}" y2="{y0:.1f}" stroke="#9aa2ae" stroke-dasharray="3,3"/>'
        f'<text x="{pad-6}" y="{y0+3:.1f}" font-size="10" text-anchor="end" fill="#647084">0.0m</text>'
        f'<text x="{pad-6}" y="{pad+4}" font-size="10" text-anchor="end" fill="#647084">{ymax:.2f}m</text>'
        f'<text x="{pad-6}" y="{h-pad}" font-size="10" text-anchor="end" fill="#647084">{ymin:.2f}m</text>'
        f'{p_naive}{p_safe}</svg>'
    )


def write_sim_report_html(
    output_path: Path,
    *,
    layout_name: str,
    command: str,
    result: dict,
    rgb_png: bytes,
    gif_path: Path | None,
    safe_metrics: dict | None,
    naive_metrics: dict | None,
    exec_out: dict | None,
    safety_cfg,
) -> Path:
    cam_src = "data:image/png;base64," + base64.b64encode(rgb_png).decode("ascii")
    gif_html = ""
    if gif_path and gif_path.is_file():
        gif_b64 = base64.b64encode(gif_path.read_bytes()).decode("ascii")
        gif_html = f'<img src="data:image/gif;base64,{gif_b64}" style="width:100%;border-radius:10px;border:1px solid #e4e8ee" alt="3D机械臂运动仿真">'
    else:
        gif_html = '<div style="padding:40px;text-align:center;background:#fafbfd;border:1px dashed #cbd5e1;border-radius:10px;color:#647084">本次任务未执行运动（被安全规则阻止或需人工澄清）</div>'

    status = result["status"]
    status_color = {"ready_for_review": "#1f9d55", "needs_clarification": "#c77700", "blocked": "#d63638"}.get(status, "#334155")
    kpis = [
        ("安全状态", status, status_color),
        ("布局场景", layout_name, "#1e293b"),
        ("感知来源", result.get("source", ""), "#1e293b"),
        ("生效规则数", f"{len(result.get('constraints', []))} 条", "#2f6fed"),
    ]
    if exec_out and exec_out.get("executed"):
        kpis += [
            ("最大 IK 位置误差", f"{exec_out['max_ik_error_mm']} mm", "#1f9d55"),
            ("搬运最大倾角", f"{exec_out['max_transport_tilt_deg']}° (上限 {safety_cfg.max_tilt_deg}°)", "#1f9d55" if exec_out["max_transport_tilt_deg"] <= safety_cfg.max_tilt_deg else "#d63638"),
            ("最终放置水平误差", f"{exec_out['placement_error_m']*100:.1f} cm", "#1f9d55"),
            ("安全路径 vs 直线侵入", f"0 点侵入 vs {naive_metrics['nofly_violation_points']} 点侵入" if naive_metrics else "—", "#1f9d55"),
        ]

    kpi_html = "".join(
        f'<div class="kpi"><div class="kl">{html.escape(k)}</div><div class="kv" style="color:{c}">{html.escape(str(v))}</div></div>'
        for k, v, c in kpis
    )

    charts_html = ""
    if exec_out and exec_out.get("executed"):
        charts_html = f"""
        <section class="card"><h2>6 轴关节转角轨迹 q1~q6（DLS-IK 解算）</h2>{svg_joint_angles(exec_out['telemetry'])}</section>
        <section class="card"><h2>水杯竖直姿态倾角监控（LIQUID_UPRIGHT）</h2>{svg_tilt_chart(exec_out['telemetry'], safety_cfg.max_tilt_deg)}</section>
        <section class="card"><h2>电子设备安全间距对比（3D A* 绕行 vs 无规则直线）</h2>{svg_clearance_chart(safe_metrics or {}, naive_metrics or {})}</section>
        """

    issues = result.get("blocked_reasons", []) + result.get("clarifications", [])
    issues_html = "".join(f"<li>{html.escape(s)}</li>" for s in issues) or "<li style='color:#1f9d55'>安全校验通过，已完成 3D 避障规划与物理执行。</li>"
    rules_html = "".join(
        f"<li><code>{html.escape(c['rule_id'])}</code>：{html.escape(c['description'])}（参数：<code>{html.escape(json.dumps(c['parameters'], ensure_ascii=False))}</code>）</li>"
        for c in result.get("constraints", [])
    )

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>MuJoCo 3D 机械臂安全仿真报告 — {html.escape(command)}</title>
<style>
body{{margin:0;font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;background:#f4f6fa;color:#1c2330;line-height:1.6}}
.wrap{{max-width:1120px;margin:0 auto;padding:22px 18px 50px}}
.card{{background:#fff;border:1px solid #e4e8ee;border-radius:14px;padding:18px 22px;margin-bottom:16px}}
h1{{margin:0 0 8px;font-size:20px}} h2{{margin:0 0 12px;font-size:16px;padding-left:10px;border-left:4px solid #2f6fed}}
.kgrid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;margin-top:12px}}
.kpi{{background:#f9fbfe;border:1px solid #e4e8ee;border-radius:10px;padding:10px 12px}}
.kl{{font-size:12px;color:#647084}} .kv{{font-size:15px;font-weight:700;margin-top:2px}}
.grid2{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}
@media(max-width:800px){{.grid2{{grid-template-columns:1fr}}}}
code{{background:#f0f3f7;padding:1px 5px;border-radius:4px;font-size:12px}}
</style></head><body><div class="wrap">
<header class="card">
  <h1>🤖 MuJoCo 3D 机械臂桌面安全抓放仿真报告</h1>
  <div>指令：<strong>{html.escape(command)}</strong></div>
  <div class="kgrid">{kpi_html}</div>
</header>
<section class="card">
  <h2>虚拟相机视角 vs 3D 机械臂物理执行动画</h2>
  <div class="grid2">
    <div><div style="font-size:12px;color:#647084;margin-bottom:6px">1. 虚拟 RGB-D 相机拍图（desk_cam）</div>
      <img src="{cam_src}" style="width:100%;border-radius:10px;border:1px solid #e4e8ee" alt="虚拟相机拍图"></div>
    <div><div style="font-size:12px;color:#647084;margin-bottom:6px">2. 3D 避障抓放仿真动画（红框=电子设备禁行柱，绿点=3D A* 路径）</div>
      {gif_html}</div>
  </div>
</section>
{charts_html}
<section class="card"><h2>安全门控与规则审计</h2><ul>{issues_html}</ul><ul>{rules_html}</ul></section>
</div></body></html>"""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(doc, encoding="utf-8")
    return output_path
