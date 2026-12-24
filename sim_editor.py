"""3D 可视化桌面布局编辑器 & 自定义物品库管理器（纯标准库，零外网 CDN）。

功能：
- 左侧物品库：一键部署物体到桌面中央（含敞口有水杯、敞口空杯、带盖水杯及全部扩展物体）；
- 新增自定义物品：支持内置参数化 3D 模板或导入 .stl/.obj 网格，自动写入 data/object_catalog.json；
- 中间 3D 交互桌面：支持鼠标左键拖动红 X / 绿 Y / 蓝 Z 三色坐标系轴单轴移动，右键旋转视角，滚轮缩放；
- 右侧物品树 + 属性检查器：点选树节点即亮出三轴，修改属性后点击保存自动更新 data/sim_layouts/*.json。
"""
import argparse
import base64
import json
import re
import sys
import threading
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from safety.core import CATALOG_FILE, ROOT, InputError, reload_object_catalog
from sim.scene_builder import load_catalog, validate_layout_geometry

LAYOUTS_DIR = ROOT / "data" / "sim_layouts"
MESHES_DIR = ROOT / "data" / "meshes"
MAX_POST_BYTES = 25 * 1024 * 1024


def _safe_name(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_\-]+", "_", raw.strip()).strip("_")
    return cleaned


def handle_list_layouts() -> dict:
    LAYOUTS_DIR.mkdir(parents=True, exist_ok=True)
    items = []
    for p in sorted(LAYOUTS_DIR.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
            items.append({
                "filename": p.name,
                "name": data.get("name", p.stem),
                "description": data.get("description", ""),
                "default_command": data.get("default_command", ""),
                "count": len(data.get("objects") or []),
            })
        except Exception:
            continue
    return {"ok": True, "layouts": items}


def handle_get_layout(filename: str) -> dict:
    fname = Path(filename).name
    path = LAYOUTS_DIR / fname
    if not path.is_file():
        raise InputError(f"布局文件不存在：{fname}")
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return {"ok": True, "filename": fname, "layout": data}


def handle_save_layout(payload: dict) -> dict:
    filename = (payload.get("filename") or "").strip()
    layout = payload.get("layout")
    if not isinstance(layout, dict) or not isinstance(layout.get("objects"), list) or not layout["objects"]:
        raise InputError("布局至少需要包含 1 个物体。")
    stem = _safe_name(Path(filename).stem if filename else (layout.get("name") or "custom_layout"))
    if not stem:
        raise InputError("布局文件名不合法，请使用英文字母、数字或下划线。")
    fname = f"{stem}.json"
    layout["name"] = stem

    catalog = load_catalog()
    validate_layout_geometry(layout, catalog)

    LAYOUTS_DIR.mkdir(parents=True, exist_ok=True)
    target = LAYOUTS_DIR / fname
    target.write_text(json.dumps(layout, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "filename": fname, "path": str(target)}


def handle_add_catalog_item(payload: dict) -> dict:
    cat_id = _safe_name(payload.get("category_id") or "").lower()
    if not cat_id or len(cat_id) > 40:
        raise InputError("物体类别 ID 须为 1—40 位英文/数字/下划线（例如 mouse、thermos）。")
    label = (payload.get("label") or cat_id).strip()[:40]
    raw_aliases = payload.get("aliases") or ""
    if isinstance(raw_aliases, str):
        aliases = [a.strip() for a in re.split(r"[,，、\s]+", raw_aliases) if a.strip()]
    else:
        aliases = [str(a).strip() for a in raw_aliases if str(a).strip()]
    if label and label not in aliases:
        aliases.insert(0, label)
    if cat_id not in aliases:
        aliases.append(cat_id)

    shape = (payload.get("shape") or "box").strip()
    if shape not in ("box", "cylinder", "sphere", "mug", "lidded_mug", "bottle", "laptop", "power_strip", "phone", "plant", "mesh"):
        raise InputError("不支持的 3D 形状模板。")

    try:
        # 前端按全尺寸厘米输入，转换为 MuJoCo 半尺寸（米）
        length_cm = float(payload.get("length_cm") or 8.0)
        width_cm = float(payload.get("width_cm") or 8.0)
        height_cm = float(payload.get("height_cm") or 8.0)
        mass = float(payload.get("mass") or 0.25)
    except (TypeError, ValueError) as exc:
        raise InputError("尺寸与质量必须为合法数字。") from exc
    if not (1.0 <= length_cm <= 45.0 and 1.0 <= width_cm <= 45.0 and 1.0 <= height_cm <= 40.0):
        raise InputError("物体长/宽需在 1—45 cm 之间，高需在 1—40 cm 之间。")
    if not (0.02 <= mass <= 10.0):
        raise InputError("质量需在 0.02—10.0 kg 之间。")

    sim_model = {
        "shape": shape,
        "size": [round(length_cm / 200.0, 4), round(width_cm / 200.0, 4), round(height_cm / 200.0, 4)],
        "default_color": (payload.get("default_color") or "white").strip().lower(),
        "grasp_height_ratio": 0.58,
        "mass": round(mass, 3),
    }

    if shape == "mesh":
        mesh_b64 = payload.get("mesh_base64") or ""
        mesh_name = (payload.get("mesh_filename") or "").strip()
        ext = Path(mesh_name).suffix.lower()
        if not mesh_b64 or ext not in (".stl", ".obj"):
            raise InputError("选择自定义网格时，请上传 .stl 或 .obj 文件。")
        if "," in mesh_b64 and mesh_b64.startswith("data:"):
            mesh_b64 = mesh_b64.split(",", 1)[1]
        raw_mesh = base64.b64decode(mesh_b64)
        MESHES_DIR.mkdir(parents=True, exist_ok=True)
        saved_mesh = MESHES_DIR / f"{cat_id}{ext}"
        saved_mesh.write_bytes(raw_mesh)
        mesh_scale = float(payload.get("mesh_scale") or 0.001)  # SolidWorks 默认毫米转米
        sim_model["mesh_file"] = f"data/meshes/{saved_mesh.name}"
        sim_model["mesh_scale"] = [mesh_scale, mesh_scale, mesh_scale]

    data = json.loads(CATALOG_FILE.read_text(encoding="utf-8-sig")) if CATALOG_FILE.is_file() else {"version": "1.0", "categories": {}}
    cats = data.setdefault("categories", {})
    entry = {
        "label": label,
        "aliases": aliases,
        "is_container": bool(payload.get("is_container", False)),
        "electrical": bool(payload.get("electrical", False)),
        "fragile": bool(payload.get("fragile", False)),
        "sharp": bool(payload.get("sharp", False)),
        "sim_model": sim_model,
    }
    if entry["is_container"] and payload.get("default_liquid_unknown"):
        entry["default_contains_liquid"] = None
        entry["default_fill_level"] = "unknown"
    cats[cat_id] = entry
    CATALOG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    reload_object_catalog(CATALOG_FILE)
    return {"ok": True, "category_id": cat_id, "entry": entry, "catalog": cats}


EDITOR_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>3D 桌面布局与自定义物品编辑器 — desk-safety</title>
<style>
:root{--bg:#f1f4f9;--card:#fff;--ink:#1a2233;--muted:#647084;--line:#dce3ee;--accent:#2f6fed;--ok:#1f9d55;--err:#d63638;}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--ink);height:100vh;display:flex;flex-direction:column;user-select:none}
header{background:#fff;border-bottom:1px solid var(--line);padding:9px 16px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:10px}
.brand h1{font-size:16px;margin:0}
.bar{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
button{font:inherit;cursor:pointer;border:1px solid var(--line);background:#fff;color:var(--ink);padding:5px 11px;border-radius:7px;font-size:12.5px}
button:hover:not(:disabled){background:#f2f6fc}
button.primary{background:var(--accent);color:#fff;border-color:var(--accent);font-weight:600}
button.primary:hover{background:#235cd1}
button.ok{background:var(--ok);color:#fff;border-color:var(--ok);font-weight:600}
button.danger{color:var(--err);border-color:#f3c2c2}
select,input[type=text],input[type=number]{padding:5px 8px;border:1px solid var(--line);border-radius:7px;font:inherit;font-size:12.5px;background:#fff}
.workspace{flex:1;display:grid;grid-template-columns:250px 1fr 290px;min-height:0}
.pane{background:#fff;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:10px}
.pane.left{border-right:1px solid var(--line)}
.pane.right{border-left:1px solid var(--line)}
.sec-title{font-size:12px;font-weight:700;color:var(--muted);text-transform:uppercase;letter-spacing:.3px;margin:2px 0}
.lib-grid{display:grid;grid-template-columns:1fr;gap:6px}
.lib-item{border:1px solid var(--line);border-radius:9px;padding:7px 9px;cursor:pointer;display:flex;align-items:center;justify-content:space-between;background:#fafbfd;transition:.12s}
.lib-item:hover{border-color:var(--accent);background:#eef4ff}
.lib-item .name{font-size:12.5px;font-weight:600}
.lib-item .sub{font-size:11px;color:var(--muted)}
.tag{font-size:10.5px;padding:1px 6px;border-radius:999px;background:#eef2f8;color:#475569}
.tag.blue{background:#e6f0ff;color:#1d56b8}
.tag.amber{background:#fff3dd;color:#a86400}
.tag.red{background:#fdeaea;color:#b42318}
.viewport{position:relative;background:#1e2636;overflow:hidden;display:flex;flex-direction:column}
canvas{width:100%;height:100%;display:block;cursor:grab}
canvas.dragging{cursor:grabbing}
.hud-top{position:absolute;top:10px;left:12px;right:12px;display:flex;justify-content:space-between;align-items:center;pointer-events:none}
.hud-pill{background:rgba(15,23,42,.78);color:#e2e8f0;font-size:12px;padding:5px 10px;border-radius:8px;backdrop-filter:blur(4px);pointer-events:auto;display:flex;gap:8px;align-items:center}
.hud-pill button{background:rgba(255,255,255,.12);color:#fff;border-color:rgba(255,255,255,.2);padding:3px 8px;font-size:11.5px}
.hud-pill button:hover{background:rgba(255,255,255,.24)}
.hud-pill button.active{background:var(--accent);border-color:#6ea8fe;color:#fff;font-weight:700}
.hud-bottom{position:absolute;bottom:10px;left:12px;background:rgba(15,23,42,.78);color:#cbd5e1;font-size:11.5px;padding:6px 11px;border-radius:8px;pointer-events:none}
.tree{border:1px solid var(--line);border-radius:9px;max-height:210px;overflow-y:auto;background:#fafbfd}
.tnode{padding:7px 9px;border-bottom:1px solid var(--line);display:flex;align-items:center;justify-content:space-between;cursor:pointer;font-size:12.5px}
.tnode:last-child{border-bottom:none}
.tnode.active{background:#e7f0ff;color:#1648a8;font-weight:600}
.tnode .del{color:#d63638;border:none;background:transparent;padding:0 5px;font-size:14px}
.prop-box{border:1px solid var(--line);border-radius:9px;padding:10px;background:#fafbfd;display:flex;flex-direction:column;gap:8px;font-size:12.5px}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.row3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:5px}
.field label{display:block;font-size:11px;color:var(--muted);margin-bottom:3px}
.status{font-size:12px;padding:7px 9px;border-radius:8px;display:none;line-height:1.45}
.status.ok{display:block;background:#e7f6ee;color:#1b6e42;border:1px solid #b5e4ca}
.status.err{display:block;background:#fdeeee;color:#a61d24;border:1px solid #f4c2c2}
.modal-bg{position:fixed;inset:0;background:rgba(15,23,42,.5);display:none;align-items:center;justify-content:center;z-index:20}
.modal-bg.show{display:flex}
.modal{background:#fff;border-radius:14px;width:480px;max-width:94vw;padding:18px 20px;box-shadow:0 20px 50px rgba(0,0,0,.25);display:flex;flex-direction:column;gap:10px}
.modal h2{margin:0;font-size:16px}
.chkrow{display:flex;flex-wrap:wrap;gap:12px;font-size:12.5px}
</style>
</head>
<body>
<header>
  <div class="brand">
    <h1>📐 3D 桌面布局与自定义物品编辑器</h1>
  </div>
  <div class="bar">
    <select id="layoutSel" onchange="loadSelectedLayout()"></select>
    <button onclick="newLayout()">新建布局</button>
    <button class="primary" onclick="saveLayout(false)">💾 保存当前 JSON</button>
    <button onclick="saveLayout(true)">另存为</button>
    <button class="danger" onclick="shutdownEditor()">退出</button>
  </div>
</header>

<div class="workspace">
  <!-- 左侧：物品库 -->
  <aside class="pane left">
    <div class="sec-title">水杯类（含二次澄清对比）</div>
    <div id="cupLib" class="lib-grid"></div>
    <div class="sec-title">桌面物体库（点击部署到桌中央）</div>
    <div id="otherLib" class="lib-grid"></div>
    <button class="primary" style="margin-top:4px" onclick="openNewItemModal()">➕ 新增自定义物品</button>
  </aside>

  <!-- 中间：3D 桌面交互视口 -->
  <main class="viewport">
    <div class="hud-top">
      <div class="hud-pill">
        <button id="btnModeMove" class="active" onclick="setGizmoMode('move')">↔ 平移 (W)</button>
        <button id="btnModeRotate" onclick="setGizmoMode('rotate')">🔄 旋转 (E)</button>
        <span style="color:#ff6b6b;font-weight:700">━ X</span>
        <span style="color:#51cf66;font-weight:700">━ Y</span>
        <span style="color:#4dabf7;font-weight:700">━ Z</span>
        <span id="dragInfo" style="color:#ffd43b"></span>
      </div>
      <div class="hud-pill">
        <button onclick="setCamPreset('iso')">默认斜视</button>
        <button onclick="setCamPreset('top')">正俯视</button>
        <button onclick="setCamPreset('front')">正前视</button>
      </div>
    </div>
    <canvas id="cv"></canvas>
    <div class="hud-bottom">
      左键拖动 <b>三色轴箭头(平移 W)</b> 或 <b>三色旋转环(旋转 E，按住 Shift 每 15° 吸附)</b> ｜ 右键拖拽旋转视角 ｜ 滚轮缩放
    </div>
  </main>

  <!-- 右侧：物品树 + 属性面板 -->
  <aside class="pane right">
    <div class="sec-title">桌面物品树（点击选中显示三轴）</div>
    <div id="sceneTree" class="tree"></div>

    <div class="sec-title">当前选中物体属性</div>
    <div id="propBox" class="prop-box">
      <div style="color:var(--muted)">请在上方物品树或 3D 画面中点击选中一个物体。</div>
    </div>

    <div class="sec-title">布局默认机械臂指令</div>
    <input id="defaultCmdInput" type="text" placeholder="例如：把带盖水杯放到电脑左边" oninput="layoutData.default_command = this.value">

    <div id="statusBox" class="status"></div>
  </aside>
</div>

<!-- 新增自定义物品弹窗 -->
<div id="itemModal" class="modal-bg">
  <div class="modal">
    <h2>➕ 新增自定义物品（自动写入 object_catalog.json）</h2>
    <div class="row2">
      <div class="field"><label>英文类别 ID（唯一）</label><input id="mCatId" type="text" placeholder="如 mouse / kettle"></div>
      <div class="field"><label>中文显示名称</label><input id="mLabel" type="text" placeholder="如 无线鼠标 / 烧水壶"></div>
    </div>
    <div class="field"><label>中文/英文别名（逗号分隔，用于指令识别）</label><input id="mAliases" type="text" placeholder="无线鼠标, 鼠标, mouse"></div>
    <div class="row2">
      <div class="field"><label>3D 模型来源 / 形状模板</label>
        <select id="mShape" onchange="onShapeChange()">
          <option value="box">长方体 (box)</option>
          <option value="cylinder">圆柱体 (cylinder)</option>
          <option value="sphere">球体 (sphere)</option>
          <option value="mug">敞口水杯 (mug)</option>
          <option value="lidded_mug">带盖水杯 (lidded_mug)</option>
          <option value="bottle">瓶状 (bottle)</option>
          <option value="laptop">笔记本电脑 (laptop)</option>
          <option value="power_strip">插线板 (power_strip)</option>
          <option value="phone">手机 (phone)</option>
          <option value="plant">盆栽 (plant)</option>
          <option value="mesh">导入自定义 .stl / .obj 网格</option>
        </select>
      </div>
      <div class="field"><label>默认颜色</label>
        <select id="mColor">
          <option value="white">白色 white</option><option value="black">黑色 black</option>
          <option value="silver">银色 silver</option><option value="red">红色 red</option>
          <option value="blue">蓝色 blue</option><option value="green">绿色 green</option>
          <option value="gray">灰色 gray</option><option value="yellow">黄色 yellow</option>
          <option value="brown">棕色 brown</option>
        </select>
      </div>
    </div>
    <div id="meshUploadRow" class="row2" style="display:none">
      <div class="field"><label>选择 .stl / .obj 文件</label><input id="mMeshFile" type="file" accept=".stl,.obj"></div>
      <div class="field"><label>网格缩放系数（mm→m 填 0.001）</label><input id="mMeshScale" type="number" step="0.0005" value="0.001"></div>
    </div>
    <div class="row3">
      <div class="field"><label>长 X (cm)</label><input id="mLen" type="number" value="8" min="1" max="45"></div>
      <div class="field"><label>宽 Y (cm)</label><input id="mWid" type="number" value="8" min="1" max="45"></div>
      <div class="field"><label>高 Z (cm)</label><input id="mHgt" type="number" value="8" min="1" max="40"></div>
    </div>
    <div class="row2">
      <div class="field"><label>质量 (kg)</label><input id="mMass" type="number" step="0.05" value="0.25" min="0.02" max="10"></div>
      <div class="field"><label>风险与安全属性</label>
        <div class="chkrow" style="margin-top:4px">
          <label><input type="checkbox" id="mContainer"> 容器</label>
          <label><input type="checkbox" id="mElec"> 电子设备</label>
          <label><input type="checkbox" id="mFragile"> 易碎</label>
          <label><input type="checkbox" id="mSharp"> 锐利</label>
          <label><input type="checkbox" id="mLiqUnk"> 默认液体未知</label>
        </div>
      </div>
    </div>
    <div style="display:flex;justify-content:flex-end;gap:8px;margin-top:4px">
      <button onclick="closeNewItemModal()">取消</button>
      <button class="primary" onclick="submitNewCatalogItem()">保存并加入物品库</button>
    </div>
  </div>
</div>

<script>
const COLOR_HEX = {
  white:'#f1f3f5', red:'#d94848', blue:'#3b82f6', green:'#2f9e44',
  black:'#2b303a', silver:'#adb5bd', brown:'#8d5b4c', yellow:'#eab308',
  gray:'#6c757d', transparent:'#93c5fd', unknown:'#94a3b8'
};
const DESK_X = [-0.42, 0.42], DESK_Y = [-0.18, 0.26], BASE_XY = [0, -0.34];

let catalog = {};
let currentFilename = 'default_detour.json';
let layoutData = {name:'default_detour', description:'', default_command:'', objects:[]};
let selectedId = null;

// 3D 透视相机状态
let cam = {yaw: 0.52, pitch: 0.68, dist: 1.38, target: [0.0, 0.02, 0.06]};
let gizmoMode = 'move'; // 'move' | 'rotate'
let dragState = null; // {type:'rotate'|'axis'|'rotRing', axis:'x'|'y'|'z', ...}
let hoverAxis = null;
let gizmoScreen = {}; // move: {x:{p0,p1},...} ; rotate: {x:{pts2:[...], tangent2:[tx,ty]},...}

const cv = document.getElementById('cv');
const ctx = cv.getContext('2d');

function setGizmoMode(mode) {
  gizmoMode = mode;
  document.getElementById('btnModeMove').classList.toggle('active', mode === 'move');
  document.getElementById('btnModeRotate').classList.toggle('active', mode === 'rotate');
  hoverAxis = null;
  render3D();
}

function getObjRot(obj) {
  if (Array.isArray(obj.rot) && obj.rot.length === 3) {
    return [Number(obj.rot[0]) || 0, Number(obj.rot[1]) || 0, Number(obj.rot[2]) || 0];
  }
  return [0, 0, 0];
}

function setObjRot(obj, rot) {
  const norm = rot.map(a => {
    let v = Math.round((((a % 360) + 540) % 360 - 180) * 10) / 10;
    if (Math.abs(v) < 0.05) v = 0;
    return v;
  });
  if (norm[0] === 0 && norm[1] === 0 && norm[2] === 0) {
    delete obj.rot;
  } else {
    obj.rot = norm;
  }
}

function eulerXYZMatrix(rxDeg, ryDeg, rzDeg) {
  const rx = rxDeg * Math.PI / 180, ry = ryDeg * Math.PI / 180, rz = rzDeg * Math.PI / 180;
  const cx = Math.cos(rx), sx = Math.sin(rx);
  const cy = Math.cos(ry), sy = Math.sin(ry);
  const cz = Math.cos(rz), sz = Math.sin(rz);
  return [
    [cy * cz, -cy * sz, sy],
    [sx * sy * cz + cx * sz, -sx * sy * sz + cx * cz, -sx * cy],
    [-cx * sy * cz + sx * sz, cx * sy * sz + sx * cz, cx * cy],
  ];
}

function rotVec3(m, v) {
  return [
    m[0][0] * v[0] + m[0][1] * v[1] + m[0][2] * v[2],
    m[1][0] * v[0] + m[1][1] * v[1] + m[1][2] * v[2],
    m[2][0] * v[0] + m[2][1] * v[1] + m[2][2] * v[2],
  ];
}

function getWorldHalfSize(obj) {
  const sp = getSpec(obj);
  const [rx, ry, rz] = getObjRot(obj);
  const [hx, hy, hz] = sp.size;
  if (Math.abs(rx) < 1e-4 && Math.abs(ry) < 1e-4 && Math.abs(rz) < 1e-4) return [hx, hy, hz];
  const m = eulerXYZMatrix(rx, ry, rz);
  return [
    Math.abs(m[0][0]) * hx + Math.abs(m[0][1]) * hy + Math.abs(m[0][2]) * hz,
    Math.abs(m[1][0]) * hx + Math.abs(m[1][1]) * hy + Math.abs(m[1][2]) * hz,
    Math.abs(m[2][0]) * hx + Math.abs(m[2][1]) * hy + Math.abs(m[2][2]) * hz,
  ];
}

function showStatus(type, msg) {
  const el = document.getElementById('statusBox');
  el.className = 'status ' + type;
  el.textContent = msg;
}

function getSpec(obj) {
  const c = catalog[obj.category] || {};
  const sm = c.sim_model || {};
  const size = obj.size || sm.size || [0.04, 0.04, 0.04];
  return {
    shape: obj.shape || sm.shape || 'box',
    size: [Number(size[0]), Number(size[1]), Number(size[2])],
    color: obj.color || sm.default_color || 'white',
  };
}

function objCenter3D(obj) {
  const ws = getWorldHalfSize(obj);
  const z = (obj.pos.length >= 3 && obj.pos[2] != null) ? Number(obj.pos[2]) : ws[2];
  return [Number(obj.pos[0]), Number(obj.pos[1]), z];
}

// 3D -> 2D 透视投影
function project3D(p) {
  const w = cv.width, h = cv.height;
  const cy = Math.cos(cam.yaw), sy = Math.sin(cam.yaw);
  const cp = Math.cos(cam.pitch), sp = Math.sin(cam.pitch);
  const camPos = [
    cam.target[0] + cam.dist * cp * sy,
    cam.target[1] - cam.dist * cp * cy,
    cam.target[2] + cam.dist * sp,
  ];
  // 相机基向量
  const f = norm3(sub3(cam.target, camPos));
  const r = norm3(cross3(f, [0, 0, 1]));
  const u = cross3(r, f);
  const rel = sub3(p, camPos);
  const x = dot3(rel, r), y = dot3(rel, u), z = dot3(rel, f);
  if (z < 0.05) return null;
  const fl = Math.min(w, h) * 1.15;
  return {x: w * 0.5 + (x / z) * fl, y: h * 0.5 - (y / z) * fl, depth: z};
}
const sub3 = (a,b) => [a[0]-b[0], a[1]-b[1], a[2]-b[2]];
const dot3 = (a,b) => a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const cross3 = (a,b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
const norm3 = (a) => { const l = Math.hypot(a[0],a[1],a[2])||1; return [a[0]/l,a[1]/l,a[2]/l]; };

function drawPoly3D(pts3, fill, stroke, lw=1) {
  const pts2 = pts3.map(project3D);
  if (pts2.some(p => !p)) return;
  ctx.beginPath();
  ctx.moveTo(pts2[0].x, pts2[0].y);
  for (let i = 1; i < pts2.length; i++) ctx.lineTo(pts2[i].x, pts2[i].y);
  ctx.closePath();
  if (fill) { ctx.fillStyle = fill; ctx.fill(); }
  if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = lw; ctx.stroke(); }
}

function drawBox3D(cx, cy, cz, hx, hy, hz, color, border='#1e293b', alpha=1, rotMat=null, localOff=[0,0,0]) {
  const [ox, oy, oz] = localOff;
  const localV = [
    [ox-hx,oy-hy,oz-hz],[ox+hx,oy-hy,oz-hz],[ox+hx,oy+hy,oz-hz],[ox-hx,oy+hy,oz-hz],
    [ox-hx,oy-hy,oz+hz],[ox+hx,oy-hy,oz+hz],[ox+hx,oy+hy,oz+hz],[ox-hx,oy+hy,oz+hz],
  ];
  const v = localV.map(lv => {
    const rv = rotMat ? rotVec3(rotMat, lv) : lv;
    return [cx + rv[0], cy + rv[1], cz + rv[2]];
  });
  const faces = [
    {idx:[4,5,6,7], shade:1.05}, {idx:[0,1,5,4], shade:0.86}, {idx:[2,3,7,6], shade:0.82},
    {idx:[1,2,6,5], shade:0.92}, {idx:[3,0,4,7], shade:0.78},
  ];
  const sorted = faces.map(f => {
    const mid = [0,0,0];
    f.idx.forEach(i => { mid[0]+=v[i][0]/4; mid[1]+=v[i][1]/4; mid[2]+=v[i][2]/4; });
    const pr = project3D(mid);
    return {...f, depth: pr ? pr.depth : 999};
  }).sort((a,b) => b.depth - a.depth);
  ctx.save();
  ctx.globalAlpha = alpha;
  sorted.forEach(f => drawPoly3D(f.idx.map(i => v[i]), shadeHex(color, f.shade), border, 1.1));
  ctx.restore();
}

function shadeHex(hex, factor) {
  const m = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex || '#adb5bd');
  if (!m) return hex;
  const c = [1,2,3].map(i => Math.max(0, Math.min(255, Math.round(parseInt(m[i], 16) * factor))));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}

function checkObjectValid(obj) {
  const ws = getWorldHalfSize(obj);
  const x = obj.pos[0], y = obj.pos[1];
  if (x < DESK_X[0] || x > DESK_X[1] || y < DESK_Y[0] || y > DESK_Y[1]) return '超出桌面范围';
  const d = Math.hypot(x - BASE_XY[0], y - BASE_XY[1]);
  if (d < 0.22 || d > 0.66) return '超出机械臂可达半径';
  for (const o of layoutData.objects) {
    if (o.id === obj.id) continue;
    const ows = getWorldHalfSize(o);
    if (Math.abs(x - o.pos[0]) < (ws[0] + ows[0] + 0.015) &&
        Math.abs(y - o.pos[1]) < (ws[1] + ows[1] + 0.015)) return `与 ${o.id} 重叠`;
  }
  return '';
}

function render3D() {
  const dpr = window.devicePixelRatio || 1;
  const rect = cv.getBoundingClientRect();
  if (cv.width !== Math.round(rect.width * dpr) || cv.height !== Math.round(rect.height * dpr)) {
    cv.width = Math.round(rect.width * dpr);
    cv.height = Math.round(rect.height * dpr);
  }
  ctx.clearRect(0, 0, cv.width, cv.height);

  // 1. 桌面主体
  drawBox3D(0, 0.02, -0.018, 0.50, 0.40, 0.018, '#d9c8b4', '#8c7a66');
  // 有效摆放区线框
  drawPoly3D([[DESK_X[0],DESK_Y[0],0.001],[DESK_X[1],DESK_Y[0],0.001],[DESK_X[1],DESK_Y[1],0.001],[DESK_X[0],DESK_Y[1],0.001]], null, 'rgba(47,111,237,0.45)', 1.5);
  // 网格
  for (let gx = -0.4; gx <= 0.401; gx += 0.1) {
    const a = project3D([gx, DESK_Y[0], 0.001]), b = project3D([gx, DESK_Y[1], 0.001]);
    if (a && b) { ctx.strokeStyle = 'rgba(0,0,0,0.08)'; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(a.x,a.y); ctx.lineTo(b.x,b.y); ctx.stroke(); }
  }
  for (let gy = -0.15; gy <= 0.251; gy += 0.1) {
    const a = project3D([DESK_X[0], gy, 0.001]), b = project3D([DESK_X[1], gy, 0.001]);
    if (a && b) { ctx.strokeStyle = 'rgba(0,0,0,0.08)'; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(a.x,a.y); ctx.lineTo(b.x,b.y); ctx.stroke(); }
  }

  // 机械臂基座标记
  drawBox3D(BASE_XY[0], BASE_XY[1], 0.04, 0.055, 0.055, 0.04, '#334155', '#0f172a');
  const bp = project3D([BASE_XY[0], BASE_XY[1], 0.10]);
  if (bp) { ctx.fillStyle = '#e2e8f0'; ctx.font = '600 12px Microsoft YaHei'; ctx.textAlign = 'center'; ctx.fillText('🤖 机械臂基座', bp.x, bp.y); }

  // 2. 按相机深度排序渲染所有桌面物体
  const sortedObjs = [...layoutData.objects].map(o => {
    const c = objCenter3D(o);
    const pr = project3D(c);
    return {obj: o, c, depth: pr ? pr.depth : 999};
  }).sort((a,b) => b.depth - a.depth);

  sortedObjs.forEach(({obj, c}) => {
    const sp = getSpec(obj);
    const [hx, hy, hz] = sp.size;
    const ws = getWorldHalfSize(obj);
    const [rx, ry, rz] = getObjRot(obj);
    const rotMat = (Math.abs(rx) > 1e-4 || Math.abs(ry) > 1e-4 || Math.abs(rz) > 1e-4) ? eulerXYZMatrix(rx, ry, rz) : null;
    const hex = COLOR_HEX[sp.color] || COLOR_HEX.unknown;
    const isSel = obj.id === selectedId;
    const err = checkObjectValid(obj);
    const border = err ? '#ff4d4f' : (isSel ? '#ffd43b' : '#1e293b');
    drawBox3D(c[0], c[1], c[2], hx, hy, hz, hex, border, 1, rotMat);

    // 特征细节（随物体本体同步 3D 旋转）：敞口有水蓝面 / 敞口空杯深灰面 / 带盖水杯顶盖+蓝钮 / 笔记本屏幕
    if (sp.shape === 'mug') {
      const topCol = obj.contains_liquid === true ? '#228be6' : '#5c6370';
      drawBox3D(c[0], c[1], c[2], hx * 0.78, hy * 0.78, 0.002, topCol, border, 1, rotMat, [0, 0, hz + 0.002]);
    } else if (sp.shape === 'lidded_mug') {
      drawBox3D(c[0], c[1], c[2], hx * 1.05, hy * 1.05, 0.005, '#e9ecef', border, 1, rotMat, [0, 0, hz + 0.004]);
      drawBox3D(c[0], c[1], c[2], hx * 0.28, hy * 0.28, 0.007, '#228be6', border, 1, rotMat, [0, 0, hz + 0.014]);
    } else if (sp.shape === 'laptop') {
      drawBox3D(c[0], c[1], c[2], hx, 0.006, hy * 0.85, '#1e293b', border, 1, rotMat, [0, hy * 0.85, hy * 0.85]);
    }

    const lbl = project3D([c[0], c[1], c[2] + ws[2] + 0.032]);
    if (lbl) {
      ctx.font = (isSel ? '700 ' : '500 ') + '12px Microsoft YaHei';
      ctx.textAlign = 'center';
      ctx.fillStyle = err ? '#ff6b6b' : (isSel ? '#ffd43b' : '#f8fafc');
      ctx.fillText(obj.id + (err ? ' ⚠️' : ''), lbl.x, lbl.y);
    }
  });

  // 3. 在选中物体上绘制 Gizmo：平移模式=三色轴箭头；旋转模式=红X/绿Y/蓝Z三色3D旋转环
  gizmoScreen = {};
  const sel = layoutData.objects.find(o => o.id === selectedId);
  if (sel) {
    const c = objCenter3D(sel);
    const p0 = project3D(c);
    if (p0 && gizmoMode === 'move') {
      const axisLen = 0.13;
      const defs = [
        {k:'x', vec:[axisLen,0,0], col:'#ff5252', label:'X'},
        {k:'y', vec:[0,axisLen,0], col:'#40c057', label:'Y'},
        {k:'z', vec:[0,0,axisLen], col:'#339af0', label:'Z'},
      ];
      defs.forEach(d => {
        const p1 = project3D([c[0]+d.vec[0], c[1]+d.vec[1], c[2]+d.vec[2]]);
        if (!p1) return;
        gizmoScreen[d.k] = {p0, p1};
        const active = (dragState && dragState.axis === d.k) || hoverAxis === d.k;
        ctx.strokeStyle = active ? '#fff' : d.col;
        ctx.lineWidth = active ? 5 : 3.2;
        ctx.beginPath(); ctx.moveTo(p0.x, p0.y); ctx.lineTo(p1.x, p1.y); ctx.stroke();
        ctx.fillStyle = d.col;
        ctx.beginPath(); ctx.arc(p1.x, p1.y, active ? 7 : 5, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = '#fff';
        ctx.font = '700 11px Consolas';
        ctx.textAlign = 'center';
        ctx.fillText(d.label, p1.x, p1.y - 9);
      });
    } else if (p0 && gizmoMode === 'rotate') {
      const ws = getWorldHalfSize(sel);
      const r = Math.max(0.095, Math.min(0.18, Math.max(ws[0], ws[1], ws[2]) + 0.045));
      const rings = [
        {k:'x', u:[0,1,0], v:[0,0,1], col:'#ff5252', label:'RX'},
        {k:'y', u:[0,0,1], v:[1,0,0], col:'#40c057', label:'RY'},
        {k:'z', u:[1,0,0], v:[0,1,0], col:'#339af0', label:'RZ'},
      ];
      const segs = 36;
      rings.forEach(rg => {
        const pts2 = [];
        for (let i = 0; i <= segs; i++) {
          const th = (i / segs) * Math.PI * 2;
          const ct = Math.cos(th), st = Math.sin(th);
          const p3 = [
            c[0] + r * (ct * rg.u[0] + st * rg.v[0]),
            c[1] + r * (ct * rg.u[1] + st * rg.v[1]),
            c[2] + r * (ct * rg.u[2] + st * rg.v[2]),
          ];
          const pr = project3D(p3);
          if (pr) pts2.push(pr);
        }
        if (pts2.length < 4) return;
        gizmoScreen[rg.k] = {pts2, center2: p0};
        const active = (dragState && dragState.axis === rg.k) || hoverAxis === rg.k;
        ctx.strokeStyle = active ? '#fff' : rg.col;
        ctx.lineWidth = active ? 4.5 : 2.6;
        ctx.beginPath();
        ctx.moveTo(pts2[0].x, pts2[0].y);
        for (let i = 1; i < pts2.length; i++) ctx.lineTo(pts2[i].x, pts2[i].y);
        ctx.stroke();
        const lp = pts2[Math.floor(segs / 8)];
        ctx.fillStyle = rg.col;
        ctx.beginPath(); ctx.arc(lp.x, lp.y, active ? 6 : 4, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = '#fff';
        ctx.font = '700 10.5px Consolas';
        ctx.textAlign = 'center';
        ctx.fillText(rg.label, lp.x, lp.y - 8);
      });
    }
  }
}

function distPointToSeg(px, py, a, b) {
  const vx = b.x - a.x, vy = b.y - a.y;
  const l2 = vx*vx + vy*vy || 1;
  const t = Math.max(0, Math.min(1, ((px - a.x)*vx + (py - a.y)*vy) / l2));
  return Math.hypot(px - (a.x + t*vx), py - (a.y + t*vy));
}

function hitTestGizmo(mx, my) {
  let best = null, bestD = 14;
  if (gizmoMode === 'move') {
    for (const k of ['x', 'y', 'z']) {
      const g = gizmoScreen[k];
      if (!g || !g.p0) continue;
      const d = distPointToSeg(mx, my, g.p0, g.p1);
      if (d < bestD) { bestD = d; best = k; }
    }
    return best;
  }
  for (const k of ['x', 'y', 'z']) {
    const g = gizmoScreen[k];
    if (!g || !g.pts2) continue;
    for (let i = 0; i < g.pts2.length - 1; i++) {
      const d = distPointToSeg(mx, my, g.pts2[i], g.pts2[i + 1]);
      if (d < bestD) { bestD = d; best = k; }
    }
  }
  return best;
}

function canvasMousePos(e) {
  const r = cv.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  return [(e.clientX - r.left) * dpr, (e.clientY - r.top) * dpr];
}

cv.addEventListener('contextmenu', e => e.preventDefault());
window.addEventListener('keydown', e => {
  if (e.target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return;
  if (e.key === 'w' || e.key === 'W') setGizmoMode('move');
  if (e.key === 'e' || e.key === 'E') setGizmoMode('rotate');
});
cv.addEventListener('mousedown', e => {
  const [mx, my] = canvasMousePos(e);
  if (e.button === 2) {
    dragState = {type:'rotate', startMouse:[mx, my], startYaw:cam.yaw, startPitch:cam.pitch};
    cv.classList.add('dragging');
    return;
  }
  if (e.button === 0) {
    const ax = hitTestGizmo(mx, my);
    if (ax && selectedId) {
      const sel = layoutData.objects.find(o => o.id === selectedId);
      const c = objCenter3D(sel);
      const g = gizmoScreen[ax];
      if (gizmoMode === 'move') {
        dragState = {
          type: 'axis', axis: ax, obj: sel, startMouse: [mx, my], startPos: [...c],
          axisVec2: [g.p1.x - g.p0.x, g.p1.y - g.p0.y],
        };
      } else {
        const startAng = Math.atan2(my - g.center2.y, mx - g.center2.x);
        dragState = {
          type: 'rotRing', axis: ax, obj: sel, center2: g.center2,
          startAng, startRot: getObjRot(sel),
        };
      }
      cv.classList.add('dragging');
      return;
    }
    // 点击 3D 物体本身直接选中
    let picked = null, bestD = 32;
    layoutData.objects.forEach(o => {
      const p = project3D(objCenter3D(o));
      if (p) {
        const d = Math.hypot(mx - p.x, my - p.y);
        if (d < bestD) { bestD = d; picked = o.id; }
      }
    });
    if (picked) selectObject(picked);
  }
});

window.addEventListener('mousemove', e => {
  const [mx, my] = canvasMousePos(e);
  if (!dragState) {
    const ax = hitTestGizmo(mx, my);
    if (ax !== hoverAxis) {
      hoverAxis = ax;
      cv.style.cursor = ax ? (gizmoMode === 'rotate' ? 'crosshair' : 'move') : 'grab';
      render3D();
    }
    return;
  }
  if (dragState.type === 'rotate') {
    const dx = mx - dragState.startMouse[0], dy = my - dragState.startMouse[1];
    cam.yaw = dragState.startYaw + dx * 0.006;
    cam.pitch = Math.max(0.15, Math.min(1.48, dragState.startPitch + dy * 0.006));
    render3D();
  } else if (dragState.type === 'axis') {
    const dx = mx - dragState.startMouse[0], dy = my - dragState.startMouse[1];
    const [vx, vy] = dragState.axisVec2;
    const len2 = vx*vx + vy*vy || 1;
    const deltaMeters = ((dx * vx + dy * vy) / len2) * 0.13;
    const o = dragState.obj;
    const ws = getWorldHalfSize(o);
    let nx = dragState.startPos[0], ny = dragState.startPos[1], nz = dragState.startPos[2];
    if (dragState.axis === 'x') nx = Math.round(Math.max(-0.42, Math.min(0.42, nx + deltaMeters)) * 1000) / 1000;
    if (dragState.axis === 'y') ny = Math.round(Math.max(-0.18, Math.min(0.26, ny + deltaMeters)) * 1000) / 1000;
    if (dragState.axis === 'z') nz = Math.round(Math.max(ws[2], Math.min(0.32, nz + deltaMeters)) * 1000) / 1000;
    o.pos = (Math.abs(nz - ws[2]) < 0.003) ? [nx, ny] : [nx, ny, nz];
    document.getElementById('dragInfo').textContent = `拖动 ${dragState.axis.toUpperCase()} 轴：(${nx.toFixed(3)}, ${ny.toFixed(3)}, ${nz.toFixed(3)}) m`;
    renderProps();
    render3D();
  } else if (dragState.type === 'rotRing') {
    const curAng = Math.atan2(my - dragState.center2.y, mx - dragState.center2.x);
    let dAng = (curAng - dragState.startAng) * 180 / Math.PI;
    if (dAng > 180) dAng -= 360;
    if (dAng < -180) dAng += 360;
    const idx = dragState.axis === 'x' ? 0 : (dragState.axis === 'y' ? 1 : 2);
    const rot = [...dragState.startRot];
    let nextVal = rot[idx] - dAng;
    if (e.shiftKey) nextVal = Math.round(nextVal / 15) * 15;
    rot[idx] = nextVal;
    setObjRot(dragState.obj, rot);
    const curR = getObjRot(dragState.obj);
    document.getElementById('dragInfo').textContent = `绕 ${dragState.axis.toUpperCase()} 轴旋转：${curR[idx].toFixed(1)}°` + (e.shiftKey ? ' (15°吸附)' : '');
    renderProps();
    render3D();
  }
});

window.addEventListener('mouseup', () => {
  if (dragState) {
    dragState = null;
    cv.classList.remove('dragging');
    document.getElementById('dragInfo').textContent = '';
    renderTree();
    render3D();
  }
});

cv.addEventListener('wheel', e => {
  e.preventDefault();
  cam.dist = Math.max(0.7, Math.min(2.6, cam.dist * (e.deltaY > 0 ? 1.08 : 0.92)));
  render3D();
}, {passive:false});

function setCamPreset(kind) {
  if (kind === 'iso') cam = {yaw:0.52, pitch:0.68, dist:1.38, target:[0,0.02,0.06]};
  if (kind === 'top') cam = {yaw:0.0, pitch:1.48, dist:1.30, target:[0,0.04,0.0]};
  if (kind === 'front') cam = {yaw:0.0, pitch:0.32, dist:1.35, target:[0,0.02,0.08]};
  render3D();
}

// ---------------- 物品库、物品树与属性 ----------------

function renderLibrary() {
  const cupBox = document.getElementById('cupLib');
  const cupCards = [
    {cat:'cup', title:'🥤 敞口水杯（有水）', sub:'顶面可见蓝色液面', tag:'含液体', cls:'blue', liquid:true, fill:'partial'},
    {cat:'cup', title:'🫙 敞口水杯（空杯）', sub:'顶面无水，普通易碎', tag:'空杯', cls:'', liquid:false, fill:'empty'},
    {cat:'lidded_cup', title:'🫖 带盖水杯', sub:'盖盖未知，运动前二次澄清', tag:'需澄清', cls:'amber', liquid:null, fill:'unknown'},
  ];
  cupBox.innerHTML = cupCards.map((c, i) => `
    <div class="lib-item" onclick="deployCupVariant(${i})">
      <div><div class="name">${c.title}</div><div class="sub">${c.sub}</div></div>
      <span class="tag ${c.cls}">${c.tag}</span>
    </div>
  `).join('');
  window._cupCards = cupCards;

  const otherBox = document.getElementById('otherLib');
  const entries = Object.entries(catalog).filter(([k]) => k !== 'cup' && k !== 'lidded_cup');
  otherBox.innerHTML = entries.map(([k, v]) => {
    const badge = v.electrical ? '<span class="tag red">电气</span>' : (v.sharp ? '<span class="tag red">锐利</span>' : (v.is_container ? '<span class="tag blue">容器</span>' : '<span class="tag">物体</span>'));
    const label = v.label || (v.aliases && v.aliases[0]) || k;
    return `<div class="lib-item" onclick="deployCatalogItem('${k}')">
      <div><div class="name">${label}</div><div class="sub">${k} · ${(v.sim_model&&v.sim_model.shape)||'box'}</div></div>
      ${badge}
    </div>`;
  }).join('');
}

function findCenterFreePos(cat) {
  const candidates = [[0.0, 0.05], [0.16, 0.05], [-0.16, 0.05], [0.0, -0.06], [0.22, -0.04], [-0.22, -0.04], [0.26, 0.08], [-0.26, 0.08]];
  for (const [x, y] of candidates) {
    const test = {id:'__tmp__', category:cat, pos:[x, y]};
    if (!checkObjectValid(test)) return [x, y];
  }
  return [0.0, 0.05];
}

function nextId(prefix) {
  let n = 1;
  const used = new Set(layoutData.objects.map(o => o.id));
  while (used.has(prefix + n)) n++;
  return prefix + n;
}

function deployCupVariant(idx) {
  const c = window._cupCards[idx];
  const pos = findCenterFreePos(c.cat);
  const id = nextId(c.cat);
  const obj = {
    id, category: c.cat, color: 'white', material: 'ceramic',
    contains_liquid: c.liquid, fill_level: c.fill,
    fragile: true, electrical: false, sharp: false,
    pos, evidence: `${c.title}，由 3D 编辑器部署`,
  };
  layoutData.objects.push(obj);
  selectObject(id);
  showStatus('ok', `已部署 ${c.title} (${id})，请按住红/绿/蓝三轴拖动调整位置。`);
}

function deployCatalogItem(cat) {
  const spec = catalog[cat] || {};
  const sm = spec.sim_model || {};
  const pos = findCenterFreePos(cat);
  const id = nextId(cat);
  const isCont = !!spec.is_container;
  const defLiq = ('default_contains_liquid' in spec) ? spec.default_contains_liquid : (isCont ? null : false);
  const defFill = spec.default_fill_level || (defLiq === null ? 'unknown' : 'empty');
  const obj = {
    id, category: cat, color: sm.default_color || 'white', material: spec.electrical ? 'plastic' : 'unknown',
    contains_liquid: defLiq, fill_level: defFill,
    fragile: !!spec.fragile, electrical: !!spec.electrical, sharp: !!spec.sharp,
    pos, evidence: `${spec.label || cat}，由 3D 编辑器部署`,
  };
  layoutData.objects.push(obj);
  selectObject(id);
  showStatus('ok', `已部署 ${spec.label || cat} (${id}) 到桌面，按住三轴即可移动。`);
}

function selectObject(id) {
  selectedId = id;
  renderTree();
  renderProps();
  render3D();
}

function removeObject(id) {
  layoutData.objects = layoutData.objects.filter(o => o.id !== id);
  if (selectedId === id) selectedId = layoutData.objects[0] ? layoutData.objects[0].id : null;
  renderTree();
  renderProps();
  render3D();
}

function renderTree() {
  const box = document.getElementById('sceneTree');
  if (!layoutData.objects.length) {
    box.innerHTML = '<div style="padding:12px;color:var(--muted);font-size:12px">桌面暂无物体，请从左侧物品库点击部署。</div>';
    return;
  }
  box.innerHTML = layoutData.objects.map(o => {
    const err = checkObjectValid(o);
    const liqTag = o.category === 'lidded_cup' ? '带盖' : (o.contains_liquid === true ? '有水' : (o.contains_liquid === false && o.category === 'cup' ? '空杯' : ''));
    return `<div class="tnode ${o.id === selectedId ? 'active' : ''}" onclick="selectObject('${o.id}')">
      <span>${o.id} <small style="color:var(--muted)">(${o.category}${liqTag ? '·'+liqTag : ''})</small>${err ? ' ⚠️' : ''}</span>
      <button class="del" title="删除" onclick="event.stopPropagation(); removeObject('${o.id}')">×</button>
    </div>`;
  }).join('');
}

function renderProps() {
  const box = document.getElementById('propBox');
  const o = layoutData.objects.find(x => x.id === selectedId);
  if (!o) { box.innerHTML = '<div style="color:var(--muted)">请在上方物品树或 3D 画面中点击选中一个物体。</div>'; return; }
  const c = objCenter3D(o);
  const r = getObjRot(o);
  const err = checkObjectValid(o);
  const liqVal = o.contains_liquid === true ? 'true' : (o.contains_liquid === false ? 'false' : 'null');
  box.innerHTML = `
    <div><strong>${o.id}</strong> (${o.category}) ${err ? `<span style="color:#d63638">⚠️ ${err}</span>` : '<span style="color:#1f9d55">✓ 位置合法</span>'}</div>
    <div class="row3">
      <div class="field"><label>X (m)</label><input type="number" step="0.01" value="${c[0].toFixed(3)}" onchange="setCoord('x', this.value)"></div>
      <div class="field"><label>Y (m)</label><input type="number" step="0.01" value="${c[1].toFixed(3)}" onchange="setCoord('y', this.value)"></div>
      <div class="field"><label>Z (m)</label><input type="number" step="0.01" value="${c[2].toFixed(3)}" onchange="setCoord('z', this.value)"></div>
    </div>
    <div class="row3">
      <div class="field"><label>RX (°)</label><input type="number" step="5" value="${r[0].toFixed(1)}" onchange="setRotAxis(0, this.value)"></div>
      <div class="field"><label>RY (°)</label><input type="number" step="5" value="${r[1].toFixed(1)}" onchange="setRotAxis(1, this.value)"></div>
      <div class="field"><label>RZ (°)</label><input type="number" step="5" value="${r[2].toFixed(1)}" onchange="setRotAxis(2, this.value)"></div>
    </div>
    <div class="row3">
      <button onclick="quickRotZ(45)">Z +45°</button>
      <button onclick="quickRotZ(90)">Z +90°</button>
      <button onclick="resetRot()">↺ 归零</button>
    </div>
    <div class="row2">
      <div class="field"><label>颜色</label>
        <select onchange="updateProp('color', this.value)">
          ${Object.keys(COLOR_HEX).map(k => `<option value="${k}" ${o.color===k?'selected':''}>${k}</option>`).join('')}
        </select>
      </div>
      <div class="field"><label>液体状态</label>
        <select onchange="updateLiquid(this.value)">
          <option value="true" ${liqVal==='true'?'selected':''}>含液体 (true)</option>
          <option value="false" ${liqVal==='false'?'selected':''}>不含液体/空 (false)</option>
          <option value="null" ${liqVal==='null'?'selected':''}>未知/需二次澄清 (null)</option>
        </select>
      </div>
    </div>
    <button onclick="snapToDesk()">⬇ 贴合桌面高度</button>
  `;
}

function setCoord(ax, val) {
  const o = layoutData.objects.find(x => x.id === selectedId);
  if (!o) return;
  const v = parseFloat(val);
  if (isNaN(v)) return;
  const c = objCenter3D(o);
  if (ax === 'x') c[0] = v;
  if (ax === 'y') c[1] = v;
  if (ax === 'z') c[2] = v;
  const ws = getWorldHalfSize(o);
  o.pos = (Math.abs(c[2] - ws[2]) < 0.003) ? [c[0], c[1]] : [c[0], c[1], c[2]];
  renderTree(); renderProps(); render3D();
}
function setRotAxis(idx, val) {
  const o = layoutData.objects.find(x => x.id === selectedId);
  if (!o) return;
  const v = parseFloat(val);
  if (isNaN(v)) return;
  const r = getObjRot(o);
  r[idx] = v;
  setObjRot(o, r);
  renderTree(); renderProps(); render3D();
}
function quickRotZ(delta) {
  const o = layoutData.objects.find(x => x.id === selectedId);
  if (!o) return;
  const r = getObjRot(o);
  r[2] += delta;
  setObjRot(o, r);
  renderTree(); renderProps(); render3D();
}
function resetRot() {
  const o = layoutData.objects.find(x => x.id === selectedId);
  if (!o) return;
  delete o.rot;
  renderTree(); renderProps(); render3D();
}
function snapToDesk() {
  const o = layoutData.objects.find(x => x.id === selectedId);
  if (!o) return;
  o.pos = [o.pos[0], o.pos[1]];
  renderProps(); render3D();
}
function updateProp(k, v) {
  const o = layoutData.objects.find(x => x.id === selectedId);
  if (!o) return;
  o[k] = v;
  render3D();
}
function updateLiquid(v) {
  const o = layoutData.objects.find(x => x.id === selectedId);
  if (!o) return;
  if (v === 'true') { o.contains_liquid = true; o.fill_level = 'partial'; }
  else if (v === 'false') { o.contains_liquid = false; o.fill_level = 'empty'; }
  else { o.contains_liquid = null; o.fill_level = 'unknown'; }
  renderTree(); render3D();
}

// ---------------- 布局读取/保存 & 新增物品 ----------------

async function init() {
  const cRes = await fetch('/api/catalog').then(r => r.json());
  catalog = cRes.catalog || {};
  renderLibrary();
  await refreshLayoutList('default_detour.json');
  window.addEventListener('resize', render3D);
}

async function refreshLayoutList(selectFile) {
  const lRes = await fetch('/api/layouts').then(r => r.json());
  const sel = document.getElementById('layoutSel');
  sel.innerHTML = (lRes.layouts || []).map(l => `<option value="${l.filename}">${l.filename} (${l.count}物体)</option>`).join('');
  if (selectFile && (lRes.layouts || []).some(l => l.filename === selectFile)) sel.value = selectFile;
  if (sel.value) await loadSelectedLayout();
}

async function loadSelectedLayout() {
  const fname = document.getElementById('layoutSel').value;
  if (!fname) return;
  const res = await fetch('/api/layout?filename=' + encodeURIComponent(fname)).then(r => r.json());
  if (!res.ok) { showStatus('err', res.error); return; }
  currentFilename = res.filename;
  layoutData = res.layout;
  document.getElementById('defaultCmdInput').value = layoutData.default_command || '';
  selectedId = layoutData.objects[0] ? layoutData.objects[0].id : null;
  renderTree(); renderProps(); render3D();
  showStatus('ok', `已加载布局 ${currentFilename}，共 ${layoutData.objects.length} 个物体。`);
}

function newLayout() {
  const name = prompt('请输入新布局的英文文件名（如 my_desk）：', 'my_desk');
  if (!name) return;
  currentFilename = name.replace(/\.json$/i, '') + '.json';
  layoutData = {name: name.replace(/\.json$/i, ''), description: '通过 3D 布局编辑器创建', default_command: '把带盖水杯放到电脑左边', objects: []};
  selectedId = null;
  document.getElementById('defaultCmdInput').value = layoutData.default_command;
  renderTree(); renderProps(); render3D();
  showStatus('ok', `已新建空白布局 ${currentFilename}，请从左侧点击部署物体并点击「保存当前 JSON」。`);
}

async function saveLayout(saveAs) {
  let fname = currentFilename;
  if (saveAs) {
    const n = prompt('另存为布局名称（英文/数字/下划线）：', layoutData.name + '_v2');
    if (!n) return;
    fname = n.replace(/\.json$/i, '') + '.json';
  }
  const res = await fetch('/api/layout/save', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({filename: fname, layout: layoutData}),
  });
  const data = await res.json();
  if (!res.ok || !data.ok) { showStatus('err', '保存失败：' + (data.error || '未知错误')); return; }
  currentFilename = data.filename;
  await refreshLayoutList(currentFilename);
  showStatus('ok', `✅ 已保存至 ${data.path}！现在可双击「运行自定义布局仿真.bat」直接运行此布局。`);
}

function openNewItemModal() { document.getElementById('itemModal').classList.add('show'); }
function closeNewItemModal() { document.getElementById('itemModal').classList.remove('show'); }
function onShapeChange() {
  document.getElementById('meshUploadRow').style.display = document.getElementById('mShape').value === 'mesh' ? 'grid' : 'none';
}

async function submitNewCatalogItem() {
  const payload = {
    category_id: document.getElementById('mCatId').value.trim(),
    label: document.getElementById('mLabel').value.trim(),
    aliases: document.getElementById('mAliases').value.trim(),
    shape: document.getElementById('mShape').value,
    default_color: document.getElementById('mColor').value,
    length_cm: parseFloat(document.getElementById('mLen').value),
    width_cm: parseFloat(document.getElementById('mWid').value),
    height_cm: parseFloat(document.getElementById('mHgt').value),
    mass: parseFloat(document.getElementById('mMass').value),
    is_container: document.getElementById('mContainer').checked,
    electrical: document.getElementById('mElec').checked,
    fragile: document.getElementById('mFragile').checked,
    sharp: document.getElementById('mSharp').checked,
    default_liquid_unknown: document.getElementById('mLiqUnk').checked,
  };
  if (payload.shape === 'mesh') {
    const f = document.getElementById('mMeshFile').files[0];
    if (!f) { alert('请选择 .stl 或 .obj 模型文件'); return; }
    payload.mesh_filename = f.name;
    payload.mesh_scale = parseFloat(document.getElementById('mMeshScale').value || '0.001');
    payload.mesh_base64 = await new Promise(resolve => {
      const r = new FileReader(); r.onload = () => resolve(r.result); r.readAsDataURL(f);
    });
  }
  const res = await fetch('/api/catalog/add', {
    method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok || !data.ok) { alert('新增失败：' + (data.error || '未知错误')); return; }
  catalog = data.catalog;
  renderLibrary();
  closeNewItemModal();
  showStatus('ok', `✅ 已新增自定义物品 ${data.category_id} 并写入 data/object_catalog.json，现可直接点击部署！`);
}

async function shutdownEditor() {
  try { await fetch('/api/shutdown', {method:'POST'}); } catch (e) {}
  document.body.innerHTML = '<div style="padding:60px;text-align:center;font-family:Microsoft YaHei,sans-serif"><h2>3D 布局编辑器已安全关闭</h2><p>您可以关闭此标签页。</p></div>';
}

init();
</script>
</body>
</html>
"""


class EditorHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _send_json(self, obj: dict, status: int = HTTPStatus.OK):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_POST_BYTES:
            raise InputError("请求体大小非法。")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if parsed.path in ("/", "/index.html"):
            body = EDITOR_HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        try:
            if parsed.path == "/api/catalog":
                self._send_json({"ok": True, "catalog": load_catalog()})
                return
            if parsed.path == "/api/layouts":
                self._send_json(handle_list_layouts())
                return
            if parsed.path == "/api/layout":
                fname = (qs.get("filename") or [""])[0]
                self._send_json(handle_get_layout(fname))
                return
            self._send_json({"ok": False, "error": "Not Found"}, HTTPStatus.NOT_FOUND)
        except InputError as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def do_POST(self):
        if self.path == "/api/shutdown":
            self._send_json({"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        try:
            payload = self._read_json()
            if self.path == "/api/layout/save":
                self._send_json(handle_save_layout(payload))
                return
            if self.path == "/api/catalog/add":
                self._send_json(handle_add_catalog_item(payload))
                return
            self._send_json({"ok": False, "error": "Not Found"}, HTTPStatus.NOT_FOUND)
        except InputError as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_json({"ok": False, "error": f"内部错误：{exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)


def create_editor_server(host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), EditorHandler)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="3D 可视化桌面布局与自定义物品编辑器")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    server = create_editor_server(args.host, args.port)
    url = f"http://{args.host}:{server.server_address[1]}/"
    print(f"3D 桌面布局编辑器已启动：{url}", flush=True)
    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
