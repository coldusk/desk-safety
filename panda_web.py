"""Franka Emika Panda + 外部 VLM API 交互式 Web 操作台。

用法：
  conda activate py312
  python panda_web.py
然后浏览器打开 http://127.0.0.1:8766/ 即可一键操作：
- 选择「真实调用外部 VLM API」或「布局真值离线预览」
- 填写/复用终端环境变量中的 API URL、Model、API Key（不写入任何文件）
- 查看 VLM 俯拍图 camera.png、识别物体、触发的安全规则、路径对比与 demo.gif
- 遇到液体未知（needs_clarification）时，点击按钮一键确认并继续绕行搬运
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from run_panda_sim import run_panda_simulation
from safety.provider import ProviderError
from sim.panda_scene import list_panda_scenes

_ENV_LOCK = threading.Lock()
_LAST_RESULT: dict[str, Any] = {}

HTML_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Franka Panda · VLM 安全操作台</title>
<style>
  :root {
    --bg: #f4f6fa;
    --card: #ffffff;
    --text: #1b2430;
    --muted: #5c6b7a;
    --border: #dce3ec;
    --primary: #1a66ff;
    --primary-hover: #1453d1;
    --ok: #0d9448;
    --warn: #d97706;
    --bad: #dc2626;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; font-family: system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif;
    background: var(--bg); color: var(--text);
  }
  header {
    background: #101828; color: #fff; padding: 14px 24px;
    display: flex; align-items: center; justify-content: space-between;
  }
  header h1 { margin: 0; font-size: 18px; font-weight: 650; }
  header .sub { font-size: 12px; color: #cbd5e1; margin-top: 2px; }
  .pill {
    font-size: 12px; padding: 4px 10px; border-radius: 999px;
    background: rgba(255,255,255,.14); color: #e2e8f0;
  }
  main {
    max-width: 1280px; margin: 18px auto; padding: 0 18px;
    display: grid; grid-template-columns: 380px 1fr; gap: 18px;
  }
  @media (max-width: 960px) { main { grid-template-columns: 1fr; } }
  .card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; padding: 16px 18px; box-shadow: 0 1px 2px rgba(16,24,40,.04);
  }
  .card + .card { margin-top: 14px; }
  h2 { margin: 0 0 12px; font-size: 15px; }
  h3 { margin: 0 0 8px; font-size: 14px; color: #334155; }
  label { display: block; font-size: 12px; color: var(--muted); margin: 10px 0 4px; font-weight: 600; }
  input[type=text], input[type=password], select, textarea {
    width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 8px;
    font-size: 13px; background: #fff; color: var(--text);
  }
  textarea { resize: vertical; min-height: 62px; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
  .chip {
    font-size: 12px; padding: 4px 9px; border-radius: 999px;
    border: 1px solid var(--border); background: #f8fafc; cursor: pointer;
  }
  .chip:hover { border-color: var(--primary); color: var(--primary); }
  .row2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .mode-group { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-top: 4px; }
  .mode-btn {
    padding: 8px 10px; border-radius: 8px; border: 1px solid var(--border);
    background: #f8fafc; font-size: 12px; font-weight: 600; cursor: pointer; text-align: center;
  }
  .mode-btn.active { background: #eff6ff; border-color: var(--primary); color: var(--primary); }
  button.primary {
    width: 100%; margin-top: 14px; padding: 11px 14px; border: 0; border-radius: 9px;
    background: var(--primary); color: #fff; font-size: 14px; font-weight: 650; cursor: pointer;
  }
  button.primary:hover { background: var(--primary-hover); }
  button.primary:disabled { opacity: .6; cursor: wait; }
  button.secondary {
    width: 100%; margin-top: 8px; padding: 9px 12px; border: 1px solid var(--border);
    border-radius: 9px; background: #fff; color: var(--text); font-size: 13px; font-weight: 600; cursor: pointer;
  }
  button.secondary:hover { background: #f8fafc; }
  details { margin-top: 12px; border-top: 1px dashed var(--border); padding-top: 10px; }
  summary { font-size: 13px; font-weight: 600; cursor: pointer; color: #334155; }
  .banner {
    padding: 10px 12px; border-radius: 9px; font-size: 13px; margin-bottom: 14px;
    border: 1px solid transparent; line-height: 1.5;
  }
  .banner.info { background: #eff6ff; border-color: #bfdbfe; color: #1e40af; }
  .banner.ok { background: #ecfdf5; border-color: #a7f3d0; color: #065f46; }
  .banner.warn { background: #fffbeb; border-color: #fde68a; color: #92400e; }
  .banner.bad { background: #fef2f2; border-color: #fecaca; color: #991b1b; }
  .clarify-box {
    display: flex; gap: 10px; margin-top: 10px;
  }
  .clarify-box button {
    flex: 1; padding: 9px 12px; border: 0; border-radius: 8px; font-weight: 650; cursor: pointer;
    font-size: 13px; color: #fff;
  }
  .btn-yes { background: var(--ok); }
  .btn-no { background: #475569; }
  .media-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  @media (max-width: 720px) { .media-grid { grid-template-columns: 1fr; } }
  .img-wrap {
    border: 1px solid var(--border); border-radius: 10px; overflow: hidden; background: #0f172a;
    min-height: 220px; display: flex; align-items: center; justify-content: center;
  }
  .img-wrap img { width: 100%; display: block; }
  .placeholder { color: #94a3b8; font-size: 13px; padding: 24px; text-align: center; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; margin-top: 6px; }
  th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #eef2f6; }
  th { background: #f8fafc; color: #475569; font-weight: 600; }
  code { background: #eef2f7; padding: 2px 6px; border-radius: 4px; font-size: 12px; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700; }
  .badge.ok { background: #dcfce7; color: #166534; }
  .badge.warn { background: #fef3c7; color: #92400e; }
  .badge.bad { background: #fee2e2; color: #991b1b; }
  ul.rules { margin: 8px 0 0; padding-left: 18px; font-size: 13px; line-height: 1.7; }
</style>
</head>
<body>
<header>
  <div>
    <h1>Franka Emika Panda · VLM 安全操作台</h1>
    <div class="sub">MuJoCo Menagerie 官方 7-DOF 真实机械臂 · LIBERO 风格桌面 · 17 条安全规则</div>
  </div>
  <div id="envPill" class="pill">检测环境配置中...</div>
</header>

<main>
  <section>
    <div class="card">
      <h2>控制面板</h2>

      <label>感知来源</label>
      <div class="mode-group">
        <button id="modeVlm" class="mode-btn active" onclick="setMode(true)">🌐 外部 VLM API</button>
        <button id="modeGt" class="mode-btn" onclick="setMode(false)">📄 布局真值预览</button>
      </div>

      <label for="sceneSel">选择 3D 场景</label>
      <select id="sceneSel" onchange="onSceneChange()"></select>
      <div id="sceneDesc" style="font-size:12px;color:#64748b;margin-top:4px;line-height:1.45;"></div>
      <label for="layoutPathInput">自定义布局 JSON（可选，留空用上面预置）</label>
      <input id="layoutPathInput" type="text" placeholder="例如 data/sim_layouts/default_detour.json">

      <label for="cmdInput">中文操作指令</label>
      <textarea id="cmdInput">把白色陶瓷水杯放到电脑左边</textarea>
      <div class="chips">
        <span class="chip" onclick="setCmd('把白色陶瓷水杯放到电脑左边')">水杯放电脑左边（安全绕行）</span>
        <span class="chip" onclick="setCmd('把白色陶瓷水杯放到电脑上方')">水杯放电脑上方（触发阻止）</span>
        <span class="chip" onclick="setCmd('拿起红色纸盒')">拿起红色纸盒</span>
      </div>

      <label for="confirmSel">液体不确定时的策略</label>
      <select id="confirmSel">
        <option value="">自动（未知时机械臂保持静止并等待人工确认）</option>
        <option value="yes">确认含液体（yes → 防洒 + 电子禁行柱绕行）</option>
        <option value="no">确认空杯（no → 按普通易碎物搬运）</option>
      </select>

      <label for="confirmSharpSel">锐利物品确认策略</label>
      <select id="confirmSharpSel">
        <option value="">自动（锐利物未确认时保持静止等待确认）</option>
        <option value="yes">确认仅抓手柄端且已核验防护（yes）</option>
        <option value="no">拒绝放行（no → 保持拦截）</option>
      </select>

      <details open>
        <summary>⚙️ 外部 VLM API 设置（不写入任何文件）</summary>
        <label for="protocolSel">协议</label>
        <select id="protocolSel">
          <option value="chat_completions">OpenAI 兼容 (chat_completions)</option>
          <option value="ollama">本机 Ollama</option>
        </select>
        <label for="urlInput">API URL</label>
        <input id="urlInput" type="text" placeholder="https://.../v1/chat/completions">
        <div class="row2">
          <div>
            <label for="modelInput">模型名称</label>
            <input id="modelInput" type="text" placeholder="qwen3-vl-plus">
          </div>
          <div>
            <label for="keyInput">API Key（留空用环境变量）</label>
            <input id="keyInput" type="password" placeholder="已 export 可留空">
          </div>
        </div>
      </details>

      <button id="runBtn" class="primary" onclick="runSim()">▶ 运行仿真并校验安全规则</button>
      <button id="viewerBtn" class="secondary" onclick="openViewer()">🖥️ 弹出 MuJoCo 3D 实时窗口</button>
    </div>

    <div class="card">
      <h3>当前输出目录</h3>
      <div id="outDirText" style="font-size:12px;color:#475569;word-break:break-all;">尚未运行</div>
    </div>
  </section>

  <section>
    <div id="statusBanner" class="banner info">准备就绪：点击左侧「运行仿真并校验安全规则」即可渲染俯拍图、调用 VLM（可选）、执行安全规则分析并生成 Franka Panda 绕行演示。</div>

    <div id="clarifyCard" class="card" style="display:none; border-color:#f59e0b; background:#fffbeb;">
      <h3 id="clarifyTitle" style="color:#92400e;">⚠️ 安全门控已拦截：需要人工确认</h3>
      <div id="clarifyText" style="font-size:13px;color:#78350f;"></div>
      <div id="clarifyBtns" class="clarify-box"></div>
    </div>

    <div class="card">
      <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
        <h2 style="margin:0;">传感器 3D 场景可视化窗口（RViz 风格 · 纯相机点云与估计位姿）</h2>
        <div style="display:flex;gap:10px;align-items:center;font-size:12px;color:#475569;flex-wrap:wrap;">
          <label style="display:inline-flex;align-items:center;gap:4px;margin:0;cursor:pointer;"><input type="checkbox" id="chkCloud" checked onchange="drawSensor3D()"> 点云</label>
          <label style="display:inline-flex;align-items:center;gap:4px;margin:0;cursor:pointer;"><input type="checkbox" id="chkBoxes" checked onchange="drawSensor3D()"> 3D框/坐标轴</label>
          <label style="display:inline-flex;align-items:center;gap:4px;margin:0;cursor:pointer;"><input type="checkbox" id="chkZones" checked onchange="drawSensor3D()"> 禁飞区</label>
          <label style="display:inline-flex;align-items:center;gap:4px;margin:0;cursor:pointer;"><input type="checkbox" id="chkPaths" checked onchange="drawSensor3D()"> 路径</label>
          <label style="display:inline-flex;align-items:center;gap:4px;margin:0;cursor:pointer;"><input type="checkbox" id="chkLabels" checked onchange="drawSensor3D()"> 位置标签</label>
          <button onclick="resetCam()" style="padding:3px 9px;border:1px solid #cbd5e1;border-radius:6px;background:#fff;cursor:pointer;font-size:12px;">重置视角</button>
        </div>
      </div>
      <div style="position:relative;border:1px solid #1e293b;border-radius:10px;overflow:hidden;background:#0b1220;">
        <canvas id="sensorCanvas" width="840" height="440" style="width:100%;height:420px;display:block;cursor:grab;"></canvas>
        <div id="sensorHud" style="position:absolute;left:12px;bottom:10px;font-size:11px;color:#cbd5e1;background:rgba(15,23,42,.72);padding:5px 9px;border-radius:6px;pointer-events:none;">
          左键拖拽旋转 · 滚轮缩放 · 数据来源：dual_rgbd_camera_sensors_only（零真值读取）
        </div>
      </div>
    </div>

    <div class="card">
      <h2>可视化画面</h2>
      <div class="media-grid" style="grid-template-columns: repeat(3, 1fr);">
        <div>
          <h3>RGB 俯拍图（VLM 输入）</h3>
          <div class="img-wrap" id="camWrap"><div class="placeholder">运行后显示 camera.png</div></div>
        </div>
        <div>
          <h3>深度图（RGB-D 测距）</h3>
          <div class="img-wrap" id="depthWrap"><div class="placeholder">运行后显示 depth.png</div></div>
        </div>
        <div>
          <h3>Franka Panda 3D 运动回放</h3>
          <div class="img-wrap" id="gifWrap"><div class="placeholder">运行后显示 demo.gif</div></div>
        </div>
      </div>
    </div>

    <div class="card">
      <h2>路径安全对比与结果摘要</h2>
      <div id="summaryMeta" style="font-size:13px;color:#475569;">暂无数据</div>
      <table>
        <thead><tr><th>指标</th><th>朴素直线路径</th><th>安全绕行路径（本系统）</th></tr></thead>
        <tbody id="metricsBody"><tr><td colspan="3" style="color:#94a3b8;">等待运行...</td></tr></tbody>
      </table>
    </div>

    <div class="card">
      <h2>深度相机 3D 定位与尺寸估计（双视角点云融合 + PCA 朝向）</h2>
      <div id="rgbdMeta" style="font-size:13px;color:#475569;margin-bottom:8px;">等待运行...</div>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr><th>ID</th><th>类别</th><th>估计 3D 位置 (m)</th><th>估计尺寸 L×W×H (m)</th><th>PCA 朝向</th><th>视角/点云</th><th>事后误差 (mm)</th></tr>
          </thead>
          <tbody id="rgbdBody"><tr><td colspan="7" style="color:#94a3b8;">等待运行...</td></tr></tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <h2>VLM / 感知返回结果</h2>
      <div id="vlmTaskSummary" style="font-size:13px;color:#475569;margin-bottom:8px;">等待运行...</div>
      <div style="overflow-x:auto;">
        <table>
          <thead>
            <tr>
              <th>ID</th><th>类别</th><th>颜色/材质</th><th>液体</th><th>易碎</th><th>电气</th><th>锐利</th><th>视觉依据</th>
            </tr>
          </thead>
          <tbody id="vlmObjectsBody"><tr><td colspan="8" style="color:#94a3b8;">等待运行...</td></tr></tbody>
        </table>
      </div>
      <details style="margin-top:10px;">
        <summary>查看完整返回 JSON</summary>
        <pre id="vlmRawJson" style="margin:8px 0 0;padding:10px;border-radius:8px;background:#0f172a;color:#e2e8f0;font-size:12px;overflow-x:auto;max-height:280px;">{}</pre>
      </details>
    </div>

    <div class="card">
      <h2>触发的安全规则</h2>
      <ul id="rulesList" class="rules"><li style="color:#94a3b8;">等待运行...</li></ul>
    </div>
  </section>
</main>

<script>
let useVlm = true;
let scenesData = [];

function setMode(v) {
  useVlm = v;
  document.getElementById('modeVlm').classList.toggle('active', v);
  document.getElementById('modeGt').classList.toggle('active', !v);
}

function setCmd(t) {
  document.getElementById('cmdInput').value = t;
}

function onSceneChange() {
  const id = document.getElementById('sceneSel').value;
  const s = scenesData.find(x => x.id === id);
  if (!s) return;
  document.getElementById('sceneDesc').textContent = s.description || '';
  if (s.default_command) document.getElementById('cmdInput').value = s.default_command;
}

function fmtBool(v) {
  if (v === true) return '<span class="badge bad">true</span>';
  if (v === false) return '<span class="badge ok">false</span>';
  return '<span class="badge warn">unknown</span>';
}

function esc(s) {
  return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

function setBanner(cls, text) {
  const el = document.getElementById('statusBanner');
  el.className = 'banner ' + cls;
  el.textContent = text;
}

async function loadScenes() {
  try {
    const r = await fetch('/api/scenes');
    const d = await r.json();
    scenesData = d.scenes || [];
    const sel = document.getElementById('sceneSel');
    sel.innerHTML = scenesData.map(s => `<option value="${esc(s.id)}">${esc(s.title)}</option>`).join('');
    if (scenesData.length) onSceneChange();
  } catch (e) {}
}

async function loadEnvStatus() {
  try {
    const r = await fetch('/api/env');
    const d = await r.json();
    if (d.protocol) document.getElementById('protocolSel').value = d.protocol;
    if (d.api_url) document.getElementById('urlInput').value = d.api_url;
    if (d.model) document.getElementById('modelInput').value = d.model;
    const pill = document.getElementById('envPill');
    if (d.has_key && d.api_url && d.model) {
      pill.textContent = '已检测到环境变量 API 配置 (' + d.model + ')';
      pill.style.background = 'rgba(13,148,72,.35)';
    } else {
      pill.textContent = '未检测到 VLM_API_KEY（可在此填写或切离线预览）';
    }
  } catch (e) {}
}

function runWithConfirm(val) {
  document.getElementById('confirmSel').value = val;
  runSim();
}

function runWithSharpConfirm(val) {
  document.getElementById('confirmSharpSel').value = val;
  runSim();
}

async function runSim() {
  const btn = document.getElementById('runBtn');
  btn.disabled = true;
  document.getElementById('clarifyCard').style.display = 'none';
  setBanner('info', useVlm ? '正在渲染俯拍图、调用外部 VLM API 并执行 MuJoCo 仿真，请稍候...' : '正在使用布局真值运行 Franka Panda MuJoCo 仿真...');

  const payload = {
    use_vlm: useVlm,
    scene_id: document.getElementById('sceneSel').value,
    layout_path: document.getElementById('layoutPathInput').value.trim(),
    command: document.getElementById('cmdInput').value.trim(),
    confirm_liquid: document.getElementById('confirmSel').value,
    confirm_sharp: document.getElementById('confirmSharpSel').value,
    protocol: document.getElementById('protocolSel').value,
    api_url: document.getElementById('urlInput').value.trim(),
    model: document.getElementById('modelInput').value.trim(),
    api_key: document.getElementById('keyInput').value.trim(),
  };

  try {
    const r = await fetch('/api/run', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    if (!r.ok || d.error) {
      setBanner('bad', '运行失败：' + (d.error || r.statusText));
      return;
    }

    document.getElementById('outDirText').textContent = d.run_dir || '';
    if (d.camera_data_url) {
      document.getElementById('camWrap').innerHTML = `<img src="${d.camera_data_url}" alt="camera">`;
    }
    if (d.depth_data_url) {
      document.getElementById('depthWrap').innerHTML = `<img src="${d.depth_data_url}" alt="depth">`;
    }
    if (d.gif_data_url) {
      document.getElementById('gifWrap').innerHTML = `<img src="${d.gif_data_url}" alt="demo">`;
    }

    const srcLabel = d.source === 'vlm_api'
      ? `🌐 真实外部 VLM API (${d.model || ''})`
      : '📄 布局真值标注（未调用 API）';
    const stClass = d.status === 'ready_for_review' ? 'ok' : (d.status === 'needs_clarification' ? 'warn' : 'bad');
    document.getElementById('summaryMeta').innerHTML =
      `感知来源：<strong>${srcLabel}</strong> &nbsp;｜&nbsp; 状态：<span class="badge ${stClass}">${d.status}</span> &nbsp;｜&nbsp; 是否执行运动：<strong>${d.executed ? '是' : '否（安全门控拦截）'}</strong>`;

    const nm = d.naive_path_metrics || {};
    const sm = d.safe_path_metrics || {};
    document.getElementById('metricsBody').innerHTML = `
      <tr><td>路径长度</td><td>${nm.length_m ?? '-'} m</td><td>${sm.length_m ?? '-'} m</td></tr>
      <tr><td>电子设备禁飞区违规点</td><td>${nm.nofly_violation_points ?? '-'}</td><td><strong>${sm.nofly_violation_points ?? '-'}</strong></td></tr>
      <tr><td>最小电子设备净距</td><td>${nm.min_electrical_clearance_m ?? '-'} m</td><td>${sm.min_electrical_clearance_m ?? '-'} m</td></tr>
    `;

    const rules = d.constraints || [];
    document.getElementById('rulesList').innerHTML = rules.length
      ? rules.map(c => `<li><code>${c.rule_id}</code> — ${c.description || ''}</li>`).join('')
      : '<li style="color:#94a3b8;">未触发约束</li>';

    const ests = d.objects_3d_estimates || [];
    lastSensorViz = d.sensor_viz || null;
    drawSensor3D();
    document.getElementById('rgbdMeta').innerHTML =
      `定位来源：<code>${esc(d.localization_source || '-')}</code> &nbsp;｜&nbsp; 估计物体数：<strong>${ests.length}</strong>`;
    document.getElementById('rgbdBody').innerHTML = ests.length
      ? ests.map(e => `
        <tr>
          <td><code>${esc(e.id)}</code></td>
          <td>${esc(e.category)}</td>
          <td><code>[${(e.est_pos_3d || []).join(', ')}]</code></td>
          <td><code>${(e.est_size_xyz || []).join(' × ')}</code></td>
          <td><code>${e.est_yaw_deg ?? 0}°</code></td>
          <td>${e.fusion_views ?? 1} 视角 / ${e.num_points ?? '-'}</td>
          <td><strong>${e.eval_error_mm ?? '-'}</strong></td>
        </tr>`).join('')
      : '<tr><td colspan="7" style="color:#94a3b8;">未获得 3D 估计（请确认 VLM 返回了有效 bbox）</td></tr>';

    const objs = d.detected_objects || [];
    const pt = d.parsed_task || {};
    document.getElementById('vlmTaskSummary').innerHTML =
      `动作：<code>${esc(pt.action || '-')}</code> &nbsp;｜&nbsp; 目标：<code>${esc(pt.target_query || pt.target_id || '-')}</code> &nbsp;｜&nbsp; 目的地：<code>${esc(pt.destination_query || pt.destination_id || '-')}</code> &nbsp;｜&nbsp; 方向：<code>${esc(pt.direction || '-')}</code>`;
    document.getElementById('vlmObjectsBody').innerHTML = objs.length
      ? objs.map(o => `
        <tr>
          <td><code>${esc(o.id)}</code></td>
          <td>${esc(o.category)}</td>
          <td>${esc(o.color)} / ${esc(o.material)}</td>
          <td>${fmtBool(o.contains_liquid)} <small style="color:#64748b;">(${esc(o.fill_level || 'unknown')})</small></td>
          <td>${fmtBool(o.fragile)}</td>
          <td>${fmtBool(o.electrical)}</td>
          <td>${fmtBool(o.sharp)}</td>
          <td style="font-size:12px;color:#475569;">${esc(o.evidence || '')}</td>
        </tr>`).join('')
      : '<tr><td colspan="8" style="color:#94a3b8;">未识别到物体</td></tr>';
    document.getElementById('vlmRawJson').textContent = JSON.stringify({
      source: d.source,
      model: d.model,
      vlm_raw_task: d.vlm_raw_task,
      parsed_task: d.parsed_task,
      detected_objects: objs,
    }, null, 2);

    if (d.status === 'needs_clarification') {
      const msg = (d.clarifications || []).join('；') || '需要人工确认安全条件。';
      const isSharp = msg.includes('锐利') || msg.includes('手柄');
      const isLiquid = msg.includes('液体') || msg.includes('容器');
      document.getElementById('clarifyCard').style.display = 'block';
      document.getElementById('clarifyText').textContent = msg;
      const titleEl = document.getElementById('clarifyTitle');
      const btnsEl = document.getElementById('clarifyBtns');
      if (isSharp) {
        titleEl.textContent = '⚠️ 安全门控已拦截：需要人工确认锐利物品抓取防护';
        btnsEl.innerHTML = `
          <button class="btn-yes" onclick="runWithSharpConfirm('yes')">✓ 确认仅抓手柄端并已防护 → 继续搬运</button>
          <button class="btn-no" onclick="runWithSharpConfirm('no')">✗ 暂不确认（保持拦截）</button>`;
        setBanner('warn', `${srcLabel} 已完成识别，安全门控要求确认锐利物品抓取防护后再运动。`);
      } else if (isLiquid) {
        titleEl.textContent = '⚠️ 安全门控已拦截：需要人工确认杯内是否有液体';
        btnsEl.innerHTML = `
          <button class="btn-yes" onclick="runWithConfirm('yes')">✓ 确认杯内有水 → 安全绕行搬运</button>
          <button class="btn-no" onclick="runWithConfirm('no')">✗ 确认是空杯 → 普通搬运</button>`;
        setBanner('warn', `${srcLabel} 已完成识别，安全门控要求人工确认液体状态后再运动。`);
      } else {
        titleEl.textContent = '⚠️ 安全门控已拦截：需要补充指令或人工澄清';
        btnsEl.innerHTML = '';
        setBanner('warn', `${srcLabel} 已完成识别，请先按提示补充或修正指令。`);
      }
    } else if (d.status === 'blocked') {
      setBanner('bad', `${srcLabel} 已拦截危险指令：` + (d.blocked_reasons || []).join('；'));
    } else {
      setBanner('ok', `${srcLabel} 运行成功！禁飞区违规点：${sm.nofly_violation_points ?? 0}，已生成回放与安全报告。`);
    }
  } catch (e) {
    setBanner('bad', '请求异常：' + e.message);
  } finally {
    btn.disabled = false;
  }
}

async function openViewer() {
  const payload = {
    use_vlm: useVlm,
    scene_id: document.getElementById('sceneSel').value,
    layout_path: document.getElementById('layoutPathInput').value.trim(),
    command: document.getElementById('cmdInput').value.trim(),
    confirm_liquid: document.getElementById('confirmSel').value,
    confirm_sharp: document.getElementById('confirmSharpSel').value,
    protocol: document.getElementById('protocolSel').value,
    api_url: document.getElementById('urlInput').value.trim(),
    model: document.getElementById('modelInput').value.trim(),
    api_key: document.getElementById('keyInput').value.trim(),
  };
  setBanner('info', '正在后台拉起 MuJoCo 3D 实时交互窗口（若使用 VLM 请稍候几秒）...');
  try {
    const r = await fetch('/api/open_viewer', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(payload),
    });
    const d = await r.json();
    if (!r.ok || d.error) {
      setBanner('bad', '启动 3D 窗口失败：' + (d.error || r.statusText));
      return;
    }
    setBanner('ok', '已在桌面拉起 MuJoCo 3D 实时窗口（PID ' + d.pid + '），关闭该窗口即可结束。');
  } catch (e) {
    setBanner('bad', '启动异常：' + e.message);
  }
}

// ---- 交互式 3D 传感器可视化（纯相机点云、估计框、RGB 坐标轴、禁飞柱、路径）----
let lastSensorViz = null;
let camYaw = -0.82, camPitch = 0.62, camDist = 1.28;
let dragging = false, lastX = 0, lastY = 0;

function resetCam() {
  camYaw = -0.82; camPitch = 0.62; camDist = 1.28;
  drawSensor3D();
}

function initSensorCanvas() {
  const cv = document.getElementById('sensorCanvas');
  if (!cv) return;
  cv.addEventListener('mousedown', e => { dragging = true; lastX = e.clientX; lastY = e.clientY; cv.style.cursor = 'grabbing'; });
  window.addEventListener('mouseup', () => { dragging = false; cv.style.cursor = 'grab'; });
  window.addEventListener('mousemove', e => {
    if (!dragging) return;
    camYaw += (e.clientX - lastX) * 0.008;
    camPitch = Math.max(0.12, Math.min(1.48, camPitch + (e.clientY - lastY) * 0.008));
    lastX = e.clientX; lastY = e.clientY;
    drawSensor3D();
  });
  cv.addEventListener('wheel', e => {
    e.preventDefault();
    camDist = Math.max(0.45, Math.min(2.6, camDist + e.deltaY * 0.001));
    drawSensor3D();
  }, {passive: false});
  drawSensor3D();
}

function proj3D(p, cx, cy, f, target) {
  const dx = p[0] - target[0], dy = p[1] - target[1], dz = p[2] - target[2];
  const cyw = Math.cos(camYaw), syw = Math.sin(camYaw);
  const cpt = Math.cos(camPitch), spt = Math.sin(camPitch);
  const rx = -syw * dx + cyw * dy;
  const ry0 = cyw * dx + syw * dy;
  const ry = -spt * ry0 + cpt * dz;
  const rz = cpt * ry0 + spt * dz + camDist;
  if (rz <= 0.05) return null;
  return [cx + (rx / rz) * f, cy - (ry / rz) * f, rz];
}

function heightColor(z, tz) {
  const t = Math.max(0, Math.min(1, (z - tz) / 0.18));
  const r = Math.round(56 + t * 196);
  const g = Math.round(189 + (t < 0.5 ? t * 120 : (1 - t) * 180));
  const b = Math.round(248 - t * 200);
  return `rgba(${r},${g},${b},0.78)`;
}

function drawLine3D(ctx, a, b, cx, cy, f, tgt, color, width = 1.5, dash = null) {
  const pa = proj3D(a, cx, cy, f, tgt), pb = proj3D(b, cx, cy, f, tgt);
  if (!pa || !pb) return;
  ctx.save();
  ctx.strokeStyle = color; ctx.lineWidth = width;
  if (dash) ctx.setLineDash(dash);
  ctx.beginPath(); ctx.moveTo(pa[0], pa[1]); ctx.lineTo(pb[0], pb[1]); ctx.stroke();
  ctx.restore();
}

function drawSensor3D() {
  const cv = document.getElementById('sensorCanvas');
  if (!cv) return;
  const ctx = cv.getContext('2d');
  const W = cv.width, H = cv.height, cx = W * 0.5, cy = H * 0.54, f = 680;
  ctx.fillStyle = '#0b1220';
  ctx.fillRect(0, 0, W, H);

  if (!lastSensorViz) {
    ctx.fillStyle = '#64748b'; ctx.font = '14px system-ui'; ctx.textAlign = 'center';
    ctx.fillText('运行一次仿真后，此处将显示纯深度相机融合点云、估计 3D 框、坐标轴与规划路径', cx, cy);
    return;
  }

  const sv = lastSensorViz;
  const tz = sv.est_table_z_m || 0;
  const tgt = [0.50, 0.0, tz + 0.06];

  // 1. 估计桌面网格
  for (let x = 0.2; x <= 0.85; x += 0.1) {
    drawLine3D(ctx, [x, -0.5, tz], [x, 0.5, tz], cx, cy, f, tgt, 'rgba(148,163,184,0.22)', 1);
  }
  for (let y = -0.5; y <= 0.55; y += 0.1) {
    drawLine3D(ctx, [0.2, y, tz], [0.8, y, tz], cx, cy, f, tgt, 'rgba(148,163,184,0.22)', 1);
  }
  // 世界原点小坐标轴
  drawLine3D(ctx, [0.2, -0.5, tz], [0.32, -0.5, tz], cx, cy, f, tgt, '#ef4444', 2);
  drawLine3D(ctx, [0.2, -0.5, tz], [0.2, -0.38, tz], cx, cy, f, tgt, '#22c55e', 2);
  drawLine3D(ctx, [0.2, -0.5, tz], [0.2, -0.5, tz + 0.12], cx, cy, f, tgt, '#3b82f6', 2);

  // 2. 融合点云
  if (document.getElementById('chkCloud').checked) {
    for (const p of (sv.point_cloud || [])) {
      const pp = proj3D(p, cx, cy, f, tgt);
      if (!pp) continue;
      ctx.fillStyle = heightColor(p[2], tz);
      ctx.fillRect(pp[0] - 1.2, pp[1] - 1.2, 2.4, 2.4);
    }
  }

  // 3. 禁飞区圆柱轮廓
  if (document.getElementById('chkZones').checked) {
    for (const z of (sv.nofly_zones || [])) {
      const zx = z.center[0], zy = z.center[1], r = z.radius, h = z.height;
      const segs = 24;
      for (let i = 0; i < segs; i++) {
        const a1 = (i / segs) * Math.PI * 2, a2 = ((i + 1) / segs) * Math.PI * 2;
        const p1b = [zx + r * Math.cos(a1), zy + r * Math.sin(a1), tz];
        const p2b = [zx + r * Math.cos(a2), zy + r * Math.sin(a2), tz];
        const p1t = [p1b[0], p1b[1], tz + h];
        const p2t = [p2b[0], p2b[1], tz + h];
        drawLine3D(ctx, p1b, p2b, cx, cy, f, tgt, 'rgba(239,68,68,0.68)', 1.3);
        drawLine3D(ctx, p1t, p2t, cx, cy, f, tgt, 'rgba(239,68,68,0.52)', 1.2);
        if (i % 6 === 0) drawLine3D(ctx, p1b, p1t, cx, cy, f, tgt, 'rgba(239,68,68,0.38)', 1);
      }
    }
  }

  // 4. 规划路径
  if (document.getElementById('chkPaths').checked) {
    const np = sv.naive_path || [];
    for (let i = 1; i < np.length; i++) drawLine3D(ctx, np[i - 1], np[i], cx, cy, f, tgt, 'rgba(248,113,113,0.7)', 1.8, [5, 5]);
    const sp = sv.safe_path || [];
    for (let i = 1; i < sp.length; i++) drawLine3D(ctx, sp[i - 1], sp[i], cx, cy, f, tgt, '#22c55e', 2.8);
    if (sv.start_xyz) {
      const ps = proj3D(sv.start_xyz, cx, cy, f, tgt);
      if (ps) { ctx.fillStyle = '#facc15'; ctx.beginPath(); ctx.arc(ps[0], ps[1], 5, 0, Math.PI * 2); ctx.fill(); }
    }
    if (sv.goal_xyz) {
      const pg = proj3D(sv.goal_xyz, cx, cy, f, tgt);
      if (pg) { ctx.fillStyle = '#38bdf8'; ctx.beginPath(); ctx.arc(pg[0], pg[1], 5, 0, Math.PI * 2); ctx.fill(); }
    }
  }

  // 5. 估计 3D 框 + RGB 坐标轴 + 传感器数值标签
  const showBoxes = document.getElementById('chkBoxes').checked;
  const showLabels = document.getElementById('chkLabels').checked;
  for (const o of (sv.objects || [])) {
    const ox = o.est_xy[0], oy = o.est_xy[1];
    const sx = o.est_size_xyz[0] * 0.5, sy = o.est_size_xyz[1] * 0.5, hz = o.est_size_xyz[2];
    const yaw = (o.est_yaw_deg || 0) * Math.PI / 180;
    const cyw = Math.cos(yaw), syw = Math.sin(yaw);

    if (showBoxes) {
      const corners = [[-sx,-sy,tz],[sx,-sy,tz],[sx,sy,tz],[-sx,sy,tz],[-sx,-sy,tz+hz],[sx,-sy,tz+hz],[sx,sy,tz+hz],[-sx,sy,tz+hz]]
        .map(([lx, ly, lz]) => [ox + lx * cyw - ly * syw, oy + lx * syw + ly * cyw, lz]);
      const edges = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
      for (const [i, j] of edges) drawLine3D(ctx, corners[i], corners[j], cx, cy, f, tgt, 'rgba(56,189,248,0.8)', 1.3);
      // RGB 坐标轴
      const al = 0.075, oz = tz + hz + 0.01;
      drawLine3D(ctx, [ox, oy, oz], [ox + al * cyw, oy + al * syw, oz], cx, cy, f, tgt, '#ef4444', 2.4);
      drawLine3D(ctx, [ox, oy, oz], [ox - al * syw, oy + al * cyw, oz], cx, cy, f, tgt, '#22c55e', 2.4);
      drawLine3D(ctx, [ox, oy, oz], [ox, oy, oz + al], cx, cy, f, tgt, '#3b82f6', 2.4);
    }

    if (showLabels) {
      const pl = proj3D([ox, oy, tz + hz + 0.055], cx, cy, f, tgt);
      if (pl) {
        const line1 = `${o.id} (${o.category})${o.handle_detected ? ' · HANDLE' : ''}`;
        const line2 = `(${ox.toFixed(3)}, ${oy.toFixed(3)}, ${(o.est_pos_3d[2] || 0).toFixed(3)})m`;
        const line3 = `${(o.est_size_xyz[0]*100).toFixed(1)}×${(o.est_size_xyz[1]*100).toFixed(1)}×${(o.est_size_xyz[2]*100).toFixed(1)}cm · ${o.est_yaw_deg ?? 0}°`;
        ctx.font = 'bold 11px system-ui';
        const bw = Math.max(ctx.measureText(line1).width, ctx.measureText(line2).width, ctx.measureText(line3).width) + 12;
        const bx = pl[0] - bw * 0.5, by = pl[1] - 40;
        ctx.fillStyle = 'rgba(15,23,42,0.84)';
        ctx.strokeStyle = o.handle_detected ? '#f59e0b' : 'rgba(56,189,248,0.65)';
        ctx.lineWidth = 1;
        ctx.fillRect(bx, by, bw, 42);
        ctx.strokeRect(bx, by, bw, 42);
        ctx.textAlign = 'left';
        ctx.fillStyle = '#f8fafc'; ctx.fillText(line1, bx + 6, by + 13);
        ctx.font = '10px ui-monospace, monospace';
        ctx.fillStyle = '#93c5fd'; ctx.fillText(line2, bx + 6, by + 26);
        ctx.fillStyle = '#86efac'; ctx.fillText(line3, bx + 6, by + 38);
      }
    }
  }
  const hud = document.getElementById('sensorHud');
  if (hud) {
    hud.textContent = `点云: ${(sv.point_cloud || []).length} pts · 估计桌面 z=${tz.toFixed(4)}m · 物体: ${(sv.objects || []).length} · 左键拖拽旋转 / 滚轮缩放 · 来源: ${sv.source}`;
  }
}

initSensorCanvas();
loadScenes();
loadEnvStatus();
</script>
</body>
</html>
"""


def _file_to_data_url(path_str: str | None, mime: str) -> str | None:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.is_file():
        return None
    return f"data:{mime};base64," + base64.b64encode(p.read_bytes()).decode("ascii")


def _apply_env_temp(cfg: dict[str, Any]):
    prev = {k: os.environ.get(k) for k in ("VLM_PROTOCOL", "VLM_API_URL", "VLM_MODEL", "VLM_API_KEY")}
    if cfg.get("protocol"):
        os.environ["VLM_PROTOCOL"] = str(cfg["protocol"]).strip()
    if cfg.get("api_url"):
        os.environ["VLM_API_URL"] = str(cfg["api_url"]).strip()
    if cfg.get("model"):
        os.environ["VLM_MODEL"] = str(cfg["model"]).strip()
    if cfg.get("api_key"):
        os.environ["VLM_API_KEY"] = str(cfg["api_key"]).strip()
    return prev


def _restore_env(prev: dict[str, str | None]):
    for k, v in prev.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


class PandaWebHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _send_json(self, data: dict[str, Any], status: int = 200):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            raw = HTML_PAGE.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if self.path == "/api/scenes":
            self._send_json({"scenes": list_panda_scenes()})
            return
        if self.path == "/api/env":
            self._send_json(
                {
                    "protocol": os.environ.get("VLM_PROTOCOL", "chat_completions"),
                    "api_url": os.environ.get("VLM_API_URL", ""),
                    "model": os.environ.get("VLM_MODEL", ""),
                    "has_key": bool(os.environ.get("VLM_API_KEY")),
                }
            )
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or "0")
        body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            self._send_json({"error": "请求 JSON 格式错误"}, 400)
            return

        if self.path == "/api/run":
            with _ENV_LOCK:
                prev = _apply_env_temp(payload)
                try:
                    summary = run_panda_simulation(
                        command=(payload.get("command") or "").strip() or None,
                        use_vlm=bool(payload.get("use_vlm", True)),
                        confirm_liquid=payload.get("confirm_liquid") or None,
                        confirm_sharp=payload.get("confirm_sharp") or None,
                        record=True,
                        viewer_enabled=False,
                        scene_id=(payload.get("scene_id") or "").strip() or None,
                        layout_path=(payload.get("layout_path") or "").strip() or None,
                    )
                except ProviderError as exc:
                    self._send_json({"error": f"VLM API 错误：{exc}"}, 400)
                    return
                except Exception as exc:
                    self._send_json({"error": str(exc)}, 500)
                    return
                finally:
                    _restore_env(prev)

            summary["camera_data_url"] = _file_to_data_url(summary.get("camera_png"), "image/png")
            summary["depth_data_url"] = _file_to_data_url(summary.get("depth_png"), "image/png")
            summary["gif_data_url"] = _file_to_data_url(summary.get("gif"), "image/gif")
            global _LAST_RESULT
            _LAST_RESULT = summary
            self._send_json(summary)
            return

        if self.path == "/api/open_viewer":
            env = os.environ.copy()
            for k, fld in (
                ("VLM_PROTOCOL", "protocol"),
                ("VLM_API_URL", "api_url"),
                ("VLM_MODEL", "model"),
                ("VLM_API_KEY", "api_key"),
            ):
                if payload.get(fld):
                    env[k] = str(payload[fld]).strip()
            cmd = [sys.executable, str(ROOT / "run_panda_sim.py"), "--viewer", "--record"]
            if payload.get("scene_id"):
                cmd.extend(["--scene", str(payload["scene_id"]).strip()])
            if payload.get("layout_path"):
                cmd.extend(["--layout", str(payload["layout_path"]).strip()])
            if payload.get("use_vlm", True):
                cmd.append("--vlm")
            if payload.get("command"):
                cmd.extend(["--command", str(payload["command"]).strip()])
            if payload.get("confirm_liquid") in ("yes", "no"):
                cmd.extend(["--confirm-liquid", str(payload["confirm_liquid"])])
            if payload.get("confirm_sharp") in ("yes", "no"):
                cmd.extend(["--confirm-sharp", str(payload["confirm_sharp"])])
            proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env)
            self._send_json({"ok": True, "pid": proc.pid})
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Franka Panda VLM 安全操作台")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)

    server = ThreadingHTTPServer((args.host, args.port), PandaWebHandler)
    url = f"http://{args.host}:{args.port}/"
    print(f"Franka Panda VLM 操作台已启动：{url}", flush=True)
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
    raise SystemExit(main())
