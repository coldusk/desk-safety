"""把 analyze() 的结构化结果渲染为自包含 HTML 可视化页面。

不依赖浏览器自动化、前端框架或本地服务；生成的单个 HTML 文件可直接用浏览器打开（file://）。
可视化内容：场景物体（含风险属性徽标与归一化包围框）、任务解析（目标/目的地/方向）、
安全约束（按严重程度着色）、待澄清与禁止项、建议步骤与使用限制。
"""
import base64
import html
import json
from pathlib import Path

# 类别 → (展示名, 主题色, 图标)
CATEGORY_STYLE = {
    "cup": ("水杯", "#5aa7e8", "🥤"),
    "bottle": ("瓶子", "#58c27d", "🍾"),
    "laptop": ("笔记本", "#8a93a6", "💻"),
    "box": ("纸盒", "#c9a06a", "📦"),
    "tissue": ("抽纸", "#b9bec7", "🧻"),
    "power_strip": ("插线板", "#e6b93c", "🔌"),
    "knife": ("刀具", "#e06b6b", "🔪"),
    "plant": ("盆栽", "#67b96a", "🪴"),
    "phone": ("手机", "#a884e0", "📱"),
    "bowl": ("碗", "#e0955a", "🥣"),
    "keyboard": ("键盘", "#6c7a89", "⌨️"),
    "monitor": ("显示器", "#4c7fe0", "🖥️"),
}

SEVERITY_STYLE = {
    "high": ("高危", "#e5484d", "#fdeaea"),
    "medium": ("中危", "#e8942e", "#fdf1e3"),
    "low": ("低危", "#5b6470", "#eef0f3"),
}

ACTION_LABEL = {"pick": "抓取", "place": "放置", "touch": "触碰", "unknown": "不支持/待澄清"}
DIRECTION_LABEL = {"left": "左", "right": "右", "above": "上方", "below": "下方",
                   "front": "前", "behind": "后", "near": "旁边", None: "未指定"}
STATUS_LABEL = {"ready_for_review": "待审核", "needs_clarification": "需要澄清", "blocked": "被规则阻止"}
STATUS_STYLE = {"ready_for_review": ("#2e8b57", "#e6f4ec"),
                "needs_clarification": ("#c07a1c", "#fdf1e3"),
                "blocked": ("#c0341d", "#fdecea")}

RULE_TYPE_LABEL = {"precondition": "前置条件", "pose_motion": "姿态/运动", "grasp": "抓取",
                   "spatial": "空间", "prohibition": "禁止", "generic": "通用"}


def _esc(value):
    return html.escape(str(value), quote=True)


def _category_style(category):
    return CATEGORY_STYLE.get(category, (category, "#c3c9d2", "📦"))


def _risk_badges(obj):
    badges = []
    if obj.get("contains_liquid") is True:
        badges.append(("液体", "#2f7bd8", "#e5f0ff"))
    elif obj.get("contains_liquid") is None and obj.get("category") in ("cup", "bottle", "bowl"):
        badges.append(("液体未知", "#7a8aa0", "#f0f2f5"))
    if obj.get("fragile") is True:
        badges.append(("易碎", "#7a5bb8", "#f0e9fb"))
    if obj.get("electrical") is True:
        badges.append(("电气", "#c99a10", "#fdf6df"))
    if obj.get("sharp") is True:
        badges.append(("锐利", "#c0341d", "#fdecea"))
    return badges


def _badge(text, fg, bg):
    return (f'<span class="badge" style="color:{fg};background:{bg};border-color:{fg}40;">'
            f"{_esc(text)}</span>")


def _render_scene(scene, scene_image_bytes, task=None):
    objects = scene["objects"]
    target_id = task.get("target_id") if task else None
    dest_id = task.get("destination_id") if task else None
    has_bbox = any(o.get("bbox") for o in objects)
    if scene_image_bytes:
        # 有图像时始终嵌入；存在 bbox 才叠加包围框，并对目标/目的地做角色高亮。
        mime = "image/png" if scene_image_bytes.startswith(b"\x89PNG") else "image/jpeg"
        src = f"data:{mime};base64," + base64.b64encode(scene_image_bytes).decode("ascii")
        boxes = []
        if has_bbox:
            for obj in objects:
                bbox = obj.get("bbox")
                if not bbox:
                    continue
                x1, y1, x2, y2 = bbox
                color = _category_style(obj["category"])[1]
                role_cls, role_tag = "", ""
                if obj["id"] == target_id:
                    color = "#1f9d55"
                    role_cls = " ov-target"
                    role_tag = " · 目标"
                elif obj["id"] == dest_id:
                    color = "#d97706"
                    role_cls = " ov-dest"
                    role_tag = " · 目的地"
                boxes.append(f'<div class="ov{role_cls}" style="left:{x1 * 100:.3f}%;top:{y1 * 100:.3f}%;'
                             f'width:{(x2 - x1) * 100:.3f}%;height:{(y2 - y1) * 100:.3f}%;'
                             f'border-color:{color};">'
                             f'<span class="ovtag" style="background:{color};">{_esc(obj["id"])}{role_tag}</span></div>')
        scene_view = (f'<div class="sceneframe"><img class="sceneimg" src="{src}" alt="桌面场景">'
                      f'<div class="ovlayer">{"".join(boxes)}</div></div>')
    else:
        # 无图像：按归一化 bbox 绘制示意，缺失 bbox 的物体网格排布。
        boxes, missing = [], [o for o in objects if not o.get("bbox")]
        for obj in objects:
            bbox = obj.get("bbox")
            if not bbox:
                continue
            color = _category_style(obj["category"])[1]
            label = _category_style(obj["category"])[0]
            badges = "".join(_badge(*b) for b in _risk_badges(obj))
            boxes.append(f'<div class="obj" style="left:{bbox[0] * 100:.3f}%;top:{bbox[1] * 100:.3f}%;'
                         f'width:{(bbox[2] - bbox[0]) * 100:.3f}%;height:{(bbox[3] - bbox[1]) * 100:.3f}%;'
                         f'border-color:{color};background:{color}18;">'
                         f'<div class="objid" style="color:{color};">{_esc(obj["id"])}</div>'
                         f'<div class="objcat">{_esc(label)}</div>{badges}</div>')
        if missing:
            grid = '<div class="grid">' + "".join(
                f'<div class="objcard" style="border-color:{_category_style(o["category"])[1]};">'
                f'<span class="objicon">{_category_style(o["category"])[2]}</span>'
                f'<div class="objid">{_esc(o["id"])}</div>'
                f'<div class="objcat">{_esc(_category_style(o["category"])[0])}</div>'
                f'{"".join(_badge(*b) for b in _risk_badges(o))}</div>' for o in missing) + "</div>"
        else:
            grid = ""
        scene_view = (f'<div class="sceneframe"><div class="canvas">{"".join(boxes)}'
                      f'<div class="axis">归一化图像坐标（观察者视角）</div></div></div>{grid}')

    # 物体识别详情表：展示每个物体的类别、颜色、材质、风险徽标与视觉证据
    rows = []
    for obj in objects:
        cat_label, _, icon = _category_style(obj["category"])
        role = ""
        if obj["id"] == target_id:
            role = _badge("目标", "#1f9d55", "#e6f4ec")
        elif obj["id"] == dest_id:
            role = _badge("目的地", "#d97706", "#fdf1e3")
        badges = "".join(_badge(*b) for b in _risk_badges(obj)) or '<span class="muted">无高危标记</span>'
        rows.append(
            f'<tr><td><code>{_esc(obj["id"])}</code> {role}</td>'
            f'<td>{icon} {_esc(cat_label)}</td>'
            f'<td>{_esc(obj.get("color", "unknown"))} / {_esc(obj.get("material", "unknown"))}</td>'
            f'<td>{badges}</td>'
            f'<td class="muted">{_esc(obj.get("evidence", ""))}</td></tr>')
    table = (f'<table class="objtable"><thead><tr>'
             f'<th>物体 ID</th><th>类别</th><th>颜色 / 材质</th><th>风险属性</th><th>视觉依据</th>'
             f'</tr></thead><tbody>{"".join(rows)}</tbody></table>')
    return scene_view + table


def _render_task(task):
    def cell(label, value):
        return f'<div class="tcell"><div class="tlabel">{label}</div><div class="tvalue">{_esc(value)}</div></div>'

    direction = task.get("direction")
    arrow = {"left": "←", "right": "→", "above": "↑", "below": "↓",
             "front": "↗", "behind": "↙", "near": "≈"}.get(direction, "")
    dir_text = DIRECTION_LABEL.get(direction, "未指定")
    return ("".join([
        cell("动作", ACTION_LABEL.get(task.get("action"), task.get("action"))),
        cell("目标", task.get("target_id") or "（未匹配）"),
        cell("目的地", task.get("destination_id") or "（无）"),
        cell("方向", f"{arrow} {dir_text}" if arrow else dir_text),
    ]) + (f'<div class="tcell"><div class="tlabel">候选物体</div><div class="tvalue">'
          f'{_esc("、".join(task.get("candidate_ids") or []) or "无")}</div></div>'
          if task.get("candidate_ids") else ""))


def render_html(result, scene_image_bytes=None):
    """把 analyze() 的结果渲染为完整 HTML 字符串。"""
    status = result["status"]
    status_fg, status_bg = STATUS_STYLE[status]
    scene = result["scene"]
    task = result["task"]

    constraints_html = []
    for c in result["constraints"]:
        sev_label, sev_fg, sev_bg = SEVERITY_STYLE.get(c.get("severity", "low"), SEVERITY_STYLE["low"])
        params = json.dumps(c.get("parameters", {}), ensure_ascii=False, indent=2)
        hard_badge = ('<span class="badge" style="color:#7a5bb8;background:#f0e9fb;border-color:#7a5bb840;">硬约束</span>'
                      if c.get("hard") else "")
        constraints_html.append(
            f'<div class="constraint">'
            f'<div class="chead">'
            f'<span class="rid">{_esc(c["rule_id"])}</span>'
            f'<span class="badge" style="color:{sev_fg};background:{sev_bg};border-color:{sev_fg}40;">{sev_label}</span>'
            f'<span class="badge" style="color:#5b6470;background:#eef0f3;border-color:#5b647040;">'
            f'{_esc(RULE_TYPE_LABEL.get(c.get("type", "generic"), c.get("type", "generic")))}</span>'
            f'{hard_badge}'
            f'</div>'
            f'<div class="cdesc">{_esc(c.get("description", ""))}</div>'
            f'<div class="cmeta">作用对象：{_esc(c.get("subject_id"))} → {_esc(c.get("object_id") or "任务")}</div>'
            f'<div class="cmeta">依据：{_esc(c.get("evidence", ""))}</div>'
            f'<pre class="cparams">{_esc(params)}</pre>'
            f'<div class="cmeta muted">参数来源：{_esc(c.get("parameter_source", ""))}</div>'
            f'</div>')

    issues = result.get("blocked_reasons", []) + result.get("clarifications", [])
    issue_html = "".join(f'<li>{_esc(s)}</li>' for s in issues) if issues else \
        '<li class="ok">任务字段完整，仍需规划、定位与人工审核。</li>'
    human_notes = result.get("human_clarifications") or []
    human_html = (
        '<div class="humanbox"><strong>✅ 人工澄清记录：</strong>'
        + "；".join(_esc(s) for s in human_notes)
        + "</div>"
        if human_notes else ""
    )
    alts = result.get("safe_alternatives") or []
    alt_html = (
        '<div class="altbox"><strong>💡 Reflexion 安全替代建议：</strong><ul>'
        + "".join(f"<li>{_esc(s)}</li>" for s in alts)
        + "</ul></div>"
        if alts else ""
    )
    snap = result.get("input_snapshot") or {}
    snap_badge = (
        f'<span class="badge" style="color:#334155;background:#f1f5f9;border-color:#cbd5e1;">输入冻结：{_esc(snap.get("snapshot_id", ""))}</span>'
        if snap.get("snapshot_id") else ""
    )

    plan_html = "".join(f'<li><span class="stepno">{s["index"]}</span>{_esc(s["description"])}'
                        f'<span class="muted">（{_esc(s.get("state", "not_executed"))}）</span></li>'
                        for s in result.get("task_plan", [])) or '<li class="muted">尚未生成步骤。</li>'

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>桌面操作任务规范 — {_esc(result.get("command", ""))}</title>
<style>
:root {{ --ink:#1c2330; --muted:#6b7482; --line:#e4e8ee; --bg:#f6f7f9; --card:#ffffff; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif; color:var(--ink); background:var(--bg); line-height:1.6; }}
.wrap {{ max-width:1080px; margin:0 auto; padding:24px 18px 60px; }}
header {{ background:var(--card); border:1px solid var(--line); border-radius:14px; padding:20px 24px; margin-bottom:18px; }}
h1 {{ font-size:20px; margin:0 0 10px; }}
.cmd {{ font-size:16px; color:#39424f; margin:6px 0; }}
.meta {{ display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-top:10px; font-size:13px; color:var(--muted); }}
.badge {{ display:inline-flex; align-items:center; padding:1px 9px; border-radius:999px; font-size:12px; border:1px solid; white-space:nowrap; }}
.status {{ font-weight:600; }}
h2 {{ font-size:16px; margin:0 0 12px; padding-left:10px; border-left:4px solid #4c7fe0; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:14px; padding:18px 22px; margin-bottom:18px; }}
.sceneframe {{ position:relative; border:1px solid var(--line); border-radius:10px; overflow:hidden; background:#fff; }}
.sceneimg {{ display:block; width:100%; }}
.ovlayer, .canvas {{ position:absolute; inset:0; }}
.canvas {{ background:repeating-linear-gradient(0deg,#f1f4f8,#f1f4f8 1px,transparent 1px,transparent 20%),repeating-linear-gradient(90deg,#f1f4f8,#f1f4f8 1px,transparent 1px,transparent 20%); }}
.obj, .ov {{ position:absolute; border:2px solid; border-radius:6px; display:flex; flex-direction:column; align-items:flex-start; gap:2px; padding:4px 6px; overflow:hidden; }}
.ov {{ background:transparent; }}
.ov-target {{ border-width:3px; box-shadow:0 0 0 2px rgba(31,157,85,0.28); }}
.ov-dest {{ border-width:3px; border-style:dashed; box-shadow:0 0 0 2px rgba(217,119,6,0.25); }}
.ovtag {{ position:absolute; top:2px; left:2px; color:#fff; font-size:11px; padding:0 6px; border-radius:4px; }}
.objtable {{ width:100%; border-collapse:collapse; margin-top:14px; font-size:13px; }}
.objtable th, .objtable td {{ text-align:left; padding:7px 10px; border-bottom:1px solid var(--line); vertical-align:top; }}
.objtable th {{ background:#f8f9fb; color:var(--muted); font-weight:600; }}
.objid {{ font-size:12px; font-weight:700; }}
.objcat {{ font-size:11px; color:var(--muted); }}
.axis {{ position:absolute; right:6px; bottom:4px; font-size:10px; color:#9aa2ae; }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(150px,1fr)); gap:10px; margin-top:12px; }}
.objcard {{ border:1px solid; border-radius:10px; padding:10px 12px; background:#fff; }}
.objicon {{ font-size:22px; }}
.tgrid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:10px; }}
.tcell {{ border:1px solid var(--line); border-radius:10px; padding:10px 12px; background:#fbfcfe; }}
.tlabel {{ font-size:11px; color:var(--muted); }}
.tvalue {{ font-size:16px; font-weight:600; margin-top:2px; }}
ul.issues {{ margin:0; padding-left:20px; }}
ul.issues li.ok {{ color:#2e8b57; }}
.humanbox {{ margin-top:10px; padding:8px 12px; border-radius:8px; background:#e8f5ee; border:1px solid #b6dfc8; color:#1d6b42; font-size:13px; }}
.altbox {{ margin-top:10px; padding:10px 14px; border-radius:8px; background:#eff6ff; border:1px solid #bfdbfe; color:#1e40af; font-size:13px; }}
.altbox ul {{ margin:6px 0 0; padding-left:18px; }}
.constraint {{ border:1px solid var(--line); border-left:4px solid #4c7fe0; border-radius:10px; padding:12px 14px; margin-bottom:12px; background:#fbfcfe; }}
.chead {{ display:flex; flex-wrap:wrap; gap:6px; align-items:center; margin-bottom:6px; }}
.rid {{ font-family:ui-monospace,Consolas,monospace; font-weight:700; }}
.cdesc {{ margin-bottom:4px; }}
.cmeta {{ font-size:12px; color:var(--muted); }}
.cmeta.muted {{ color:#9aa2ae; }}
.cparams {{ margin:8px 0; padding:8px 10px; background:#f0f3f7; border-radius:8px; font-size:12px; overflow:auto; }}
ol.plan {{ margin:0; padding-left:22px; }}
ol.plan li {{ margin-bottom:4px; }}
.stepno {{ display:inline-block; min-width:22px; height:22px; line-height:22px; text-align:center; background:#4c7fe0; color:#fff; border-radius:6px; font-size:12px; margin-right:8px; }}
.muted {{ color:var(--muted); }}
footer {{ font-size:12px; color:var(--muted); margin-top:8px; }}
footer ul {{ margin:6px 0 0; padding-left:18px; }}
</style></head><body><div class="wrap">
<header>
  <h1>桌面操作任务规范</h1>
  <div class="cmd">指令：{_esc(result.get("command", ""))}</div>
  <div class="meta">
    <span class="badge status" style="color:{status_fg};background:{status_bg};border-color:{status_fg}40;">{STATUS_LABEL[status]}</span>
    <span>来源：{_esc(result.get("source", ""))}</span>
    {f'<span>模型：{_esc(result["model"])}</span>' if result.get("model") else ""}
    {'<span class="badge" style="color:#1d6b42;background:#e8f5ee;border-color:#1d6b4240;">含人工澄清</span>' if human_notes else ""}
    {snap_badge}
    <span>耗时：{_esc(result.get("elapsed_ms", "—"))} ms</span>
    <span>规则：{"已启用" if result.get("rules_enabled") else "已关闭（消融对照）"}</span>
    <span>可执行：{"否" if not result.get("executable") else "是"}</span>
  </div>
</header>

<section class="card"><h2>场景与物体识别（{len(scene["objects"])} 个物体）</h2>{_render_scene(scene, scene_image_bytes, task)}</section>

<section class="card"><h2>任务解析</h2><div class="tgrid">{_render_task(task)}</div></section>

<section class="card"><h2>需要处理的信息 / 澄清与禁止项</h2><ul class="issues">{issue_html}</ul>{human_html}{alt_html}</section>

<section class="card"><h2>安全约束（{len(result.get("constraints", []))} 条）</h2>
{"".join(constraints_html) or '<p class="muted">无约束（可能已关闭规则）。</p>'}</section>

<section class="card"><h2>建议步骤</h2><ol class="plan">{plan_html}</ol></section>

<footer class="card"><h2>使用限制</h2><ul>{''.join(f"<li>{_esc(s)}</li>" for s in result.get("limitations", []))}</ul></footer>
</div></body></html>"""
    return doc


def write_html(result, path, scene_image_bytes=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_html(result, scene_image_bytes), encoding="utf-8")
    return path
