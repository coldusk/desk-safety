#!/usr/bin/env python3
"""ROS 2 Jazzy + RViz2 场景切换与重新演示 Web 控制面板。

用法（确保已 export VLM_* 环境变量，或直接在页面里填写）：
  python3 /home/hj/Documents/desk-safety1/ros2_panel.py
然后浏览器打开 http://127.0.0.1:8777/
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import signal
import subprocess
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
ROS2_WS = ROOT / "ros2_ws"


def _detect_ros_setup() -> str:
    """自动探测当前系统的 ROS 2 发行版（兼容 Jazzy / Humble）。"""
    distro = os.environ.get("ROS_DISTRO", "").strip()
    candidates = ([f"/opt/ros/{distro}/setup.bash"] if distro else []) + [
        "/opt/ros/jazzy/setup.bash",
        "/opt/ros/humble/setup.bash",
    ]
    for path in candidates:
        if Path(path).is_file():
            return path
    return "/opt/ros/humble/setup.bash"

SCENES = [
    {"id": "default_detour", "title": "经典绕行（含液水杯 + 笔记本 + 插线板）", "cmd": "把白色陶瓷水杯放到电脑左边"},
    {"id": "lidded_cup_clarify", "title": "带盖水杯二次澄清", "cmd": "把带盖水杯放到电脑左边"},
    {"id": "power_strip_hazard", "title": "插线板禁飞区绕行", "cmd": "把白色陶瓷水杯放到插线板左边"},
    {"id": "sharp_tool_safety", "title": "锐利刀具安全防护", "cmd": "把刀具放到电脑左边"},
]

HTML_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Desk-Safety ROS 2 控制面板</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --border:#334155; --text:#f1f5f9; --muted:#94a3b8; --pri:#2563eb; --ok:#16a34a; --warn:#d97706; --bad:#dc2626; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,-apple-system,"PingFang SC","Microsoft YaHei",sans-serif; background:var(--bg); color:var(--text); }
  header { padding:14px 24px; background:#020617; border-bottom:1px solid var(--border); display:flex; align-items:center; justify-content:space-between; }
  header h1 { margin:0; font-size:17px; }
  .pill { font-size:12px; padding:4px 10px; border-radius:999px; background:#334155; color:#cbd5e1; font-weight:600; }
  .pill.on { background:rgba(22,163,74,.25); color:#86efac; border:1px solid rgba(34,197,94,.4); }
  main { max-width:1080px; margin:20px auto; padding:0 18px; display:grid; grid-template-columns:390px 1fr; gap:18px; }
  @media (max-width:860px){ main{ grid-template-columns:1fr; } }
  .card { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px 18px; }
  .card + .card { margin-top:14px; }
  h2 { margin:0 0 12px; font-size:15px; }
  label { display:block; font-size:12px; color:var(--muted); margin:10px 0 4px; font-weight:600; }
  select, input[type=text], input[type=password], textarea {
    width:100%; padding:8px 10px; border:1px solid var(--border); border-radius:8px;
    background:#0f172a; color:var(--text); font-size:13px;
  }
  textarea { min-height:56px; resize:vertical; }
  .btn-row { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:12px; }
  button {
    padding:10px 12px; border:0; border-radius:8px; font-size:13px; font-weight:650; cursor:pointer; color:#fff;
  }
  button.pri { background:var(--pri); width:100%; margin-top:14px; font-size:14px; }
  button.pri:hover { background:#1d4ed8; }
  button.ok { background:var(--ok); }
  button.warn { background:var(--warn); }
  button.bad { background:var(--bad); }
  button.ghost { background:#334155; }
  button:disabled { opacity:.55; cursor:wait; }
  .check { display:flex; align-items:center; gap:8px; margin-top:10px; font-size:13px; color:#e2e8f0; cursor:pointer; }
  details { margin-top:12px; border-top:1px dashed var(--border); padding-top:10px; }
  summary { font-size:12px; font-weight:600; color:var(--muted); cursor:pointer; }
  pre#logBox {
    margin:0; padding:12px; border-radius:8px; background:#020617; color:#cbd5e1;
    font-size:12px; line-height:1.5; height:420px; overflow:auto; white-space:pre-wrap; word-break:break-all;
    border:1px solid var(--border);
  }
  .msg { font-size:12px; margin-top:10px; padding:8px 10px; border-radius:8px; background:rgba(37,99,235,.15); color:#bfdbfe; border:1px solid rgba(59,130,246,.35); min-height:18px; }
</style>
</head>
<body>
<header>
  <div>
    <h1>Desk-Safety · ROS 2 (Jazzy/Humble) + RViz2 控制面板</h1>
    <div style="font-size:12px;color:#94a3b8;margin-top:2px;">一键切换场景 · 重新演示 · 调用人工确认服务 · 实时查看节点日志</div>
  </div>
  <div id="runPill" class="pill">未启动</div>
</header>

<main>
  <section>
    <div class="card">
      <h2>场景与演示控制</h2>
      <label for="sceneSel">选择场景</label>
      <select id="sceneSel" onchange="onSceneChange()"></select>

      <label for="cmdInput">中文操作指令</label>
      <textarea id="cmdInput"></textarea>

      <label class="check"><input id="vlmChk" type="checkbox" checked> 启用外部 VLM API（<code>use_vlm:=true</code>）</label>
      <label class="check"><input id="rvizChk" type="checkbox" checked> 自动打开 RViz2 窗口（<code>use_rviz:=true</code>）</label>

      <label for="confirmLiq">启动时液体预设</label>
      <select id="confirmLiq">
        <option value="">不预设（不确定时停机等我点确认）</option>
        <option value="yes">yes（确认有水，安全绕行）</option>
        <option value="no">no（确认空杯）</option>
      </select>

      <label for="confirmSharp">启动时锐利物预设</label>
      <select id="confirmSharp">
        <option value="">不预设（刀具停机等我点确认）</option>
        <option value="yes">yes（确认仅抓手柄端）</option>
      </select>

      <div style="margin-top:12px;padding:10px 12px;border:1px solid #3b82f6;border-radius:10px;background:rgba(37,99,235,0.08);">
        <div style="font-size:13px;font-weight:700;color:#93c5fd;margin-bottom:4px;">⚙️ 外部 VLM API 配置</div>
        <label>协议 (VLM_PROTOCOL)</label>
        <input id="protoIn" type="text" value="chat_completions" placeholder="chat_completions">
        <label>API URL (VLM_API_URL)</label>
        <input id="urlIn" type="text" value="https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1/chat/completions" placeholder="https://.../v1/chat/completions">
        <label>模型名 (VLM_MODEL)</label>
        <input id="modelIn" type="text" value="qwen3-vl-plus" placeholder="qwen3-vl-plus">
        <label>API Key (VLM_API_KEY)</label>
        <input id="keyIn" type="password" placeholder="填入你的 API Key（已 export 可留空）">
      </div>

      <button class="pri" onclick="startLaunch()">▶ 启动 / 切换场景并演示</button>
      <div class="btn-row">
        <button class="ok" onclick="startLaunch()">↻ 重新演示一遍</button>
        <button class="bad" onclick="stopLaunch()">⏹ 停止 ROS 节点</button>
      </div>
      <div id="tipBox" class="msg">准备就绪：点上方按钮即可拉起 ROS 2 + RViz2 演示。</div>
    </div>

    <div class="card">
      <h2>运行中人工确认（ROS 2 Service）</h2>
      <div class="btn-row">
        <button class="ok" onclick="callSrv('confirm_liquid', true)">✓ 杯内有水 (绕行)</button>
        <button class="ghost" onclick="callSrv('confirm_liquid', false)">✗ 确认空杯</button>
      </div>
      <div class="btn-row">
        <button class="warn" onclick="callSrv('confirm_sharp', true)">✓ 确认仅抓刀柄</button>
        <button class="ghost" onclick="callSrv('rerun', null)">↻ 重新感知</button>
      </div>
      <div class="btn-row">
        <button class="warn" onclick="callSrv('toggle_occlusion', true)">🟠 模拟遮挡 (CRoSS 悬停)</button>
        <button class="ok" onclick="callSrv('toggle_occlusion', false)">🟢 解除遮挡 (复测恢复)</button>
      </div>
    </div>
  </section>

  <section>
    <div class="card">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;">
        <h2 style="margin:0;">实时 ROS 2 节点日志</h2>
        <span id="metaTxt" style="font-size:12px;color:#94a3b8;">-</span>
      </div>
      <pre id="logBox">等待启动 ROS 2 节点...</pre>
    </div>
  </section>
</main>

<script>
let scenes = [];
function esc(s){ return String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }
function setTip(t){ document.getElementById('tipBox').textContent = t; }

function onSceneChange(){
  const id = document.getElementById('sceneSel').value;
  const s = scenes.find(x => x.id === id);
  if (s) document.getElementById('cmdInput').value = s.cmd || '';
}

async function init(){
  const r = await fetch('/api/init');
  const d = await r.json();
  scenes = d.scenes || [];
  document.getElementById('sceneSel').innerHTML = scenes.map(s => `<option value="${esc(s.id)}">${esc(s.title)}</option>`).join('');
  onSceneChange();
  if (d.env.protocol) document.getElementById('protoIn').value = d.env.protocol;
  if (d.env.api_url) document.getElementById('urlIn').value = d.env.api_url;
  if (d.env.model) document.getElementById('modelIn').value = d.env.model;
  setTip(d.env.has_key ? `已检测到环境变量 VLM_API_KEY (${d.env.model || ''})` : '未检测到 VLM_API_KEY：可在设置里填写或取消勾选 VLM 离线演示');
  pollStatus();
  setInterval(pollStatus, 1500);
}

async function startLaunch(){
  setTip('正在重启 ROS 2 节点并打开 RViz2...');
  const payload = {
    scene: document.getElementById('sceneSel').value,
    command: document.getElementById('cmdInput').value.trim(),
    use_vlm: document.getElementById('vlmChk').checked,
    use_rviz: document.getElementById('rvizChk').checked,
    confirm_liquid: document.getElementById('confirmLiq').value,
    confirm_sharp: document.getElementById('confirmSharp').value,
    protocol: document.getElementById('protoIn').value.trim(),
    api_url: document.getElementById('urlIn').value.trim(),
    model: document.getElementById('modelIn').value.trim(),
    api_key: document.getElementById('keyIn').value.trim(),
  };
  const r = await fetch('/api/start', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
  const d = await r.json();
  setTip(d.ok ? `已启动场景 ${payload.scene} (PID ${d.pid})` : ('启动失败：' + (d.error || '')));
  pollStatus();
}

async function stopLaunch(){
  setTip('正在停止全部 ROS 2 节点...');
  const r = await fetch('/api/stop', {method:'POST'});
  const d = await r.json();
  setTip(d.ok ? '已停止全部 ROS 2 节点。' : '停止失败');
  pollStatus();
}

async function callSrv(name, val){
  setTip(`正在调用 /desk_safety/${name} ...`);
  const r = await fetch('/api/service', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({name, val})});
  const d = await r.json();
  setTip(d.ok ? `服务调用完成：${d.output}` : `服务调用失败：${d.error || d.output}`);
  pollStatus();
}

async function pollStatus(){
  try{
    const r = await fetch('/api/status');
    const d = await r.json();
    const pill = document.getElementById('runPill');
    if (d.running){
      pill.textContent = `运行中 · ${d.scene} (PID ${d.pid})`;
      pill.className = 'pill on';
    } else {
      pill.textContent = '未启动';
      pill.className = 'pill';
    }
    document.getElementById('metaTxt').textContent = d.running ? `VLM=${d.use_vlm}` : '-';
    const box = document.getElementById('logBox');
    const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 40;
    box.textContent = (d.logs || []).join('\n') || '等待输出...';
    if (atBottom) box.scrollTop = box.scrollHeight;
  } catch(e){}
}

init();
</script>
</body>
</html>
"""


class ROS2Manager:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.scene = ""
        self.use_vlm = False
        self.logs: collections.deque[str] = collections.deque(maxlen=220)

    def _kill_group(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGINT)
                self.proc.wait(timeout=4)
            except Exception:
                try:
                    os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
                except Exception:
                    pass
        self.proc = None
        # 保险清理残余节点
        for pat in ("[m]ujoco_sim_node", "[s]afety_perception_node", "[m]otion_planner_node"):
            subprocess.run(["pkill", "-f", pat], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _reader(self, p: subprocess.Popen) -> None:
        assert p.stdout is not None
        for line in p.stdout:
            self.logs.append(line.rstrip("\n"))

    def start(self, cfg: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            self._kill_group()
            self.logs.clear()

            scene = (cfg.get("scene") or "default_detour").strip()
            use_vlm = bool(cfg.get("use_vlm", False))
            use_rviz = bool(cfg.get("use_rviz", True))
            cmd_text = (cfg.get("command") or "").strip()
            c_liq = (cfg.get("confirm_liquid") or "").strip()
            c_shp = (cfg.get("confirm_sharp") or "").strip()

            env = os.environ.copy()
            for k, fld in (
                ("VLM_PROTOCOL", "protocol"),
                ("VLM_API_URL", "api_url"),
                ("VLM_MODEL", "model"),
                ("VLM_API_KEY", "api_key"),
            ):
                if cfg.get(fld):
                    env[k] = str(cfg[fld]).strip()

            ros_setup = _detect_ros_setup()
            args = [
                f"source {ros_setup} && source {ROS2_WS}/install/setup.bash && "
                f"ros2 launch desk_safety_ros desk_safety.launch.py "
                f"scene:={scene} use_vlm:={'true' if use_vlm else 'false'} use_rviz:={'true' if use_rviz else 'false'}"
            ]
            if cmd_text:
                safe_cmd = cmd_text.replace("'", "'\"'\"'")
                args[0] += f" command:='{safe_cmd}'"
            if c_liq in ("yes", "no"):
                args[0] += f" confirm_liquid:={c_liq}"
            if c_shp in ("yes", "no"):
                args[0] += f" confirm_sharp:={c_shp}"

            p = subprocess.Popen(
                ["bash", "-c", args[0]],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                env=env,
                preexec_fn=os.setsid,
            )
            self.proc = p
            self.scene = scene
            self.use_vlm = use_vlm
            threading.Thread(target=self._reader, args=(p,), daemon=True).start()
            return {"ok": True, "pid": p.pid}

    def stop(self) -> dict[str, Any]:
        with self.lock:
            self._kill_group()
            self.logs.append("[panel] 已停止全部 ROS 2 节点。")
            return {"ok": True}

    def call_service(self, name: str, val: Any) -> dict[str, Any]:
        if name == "confirm_liquid":
            cmd = f"ros2 service call /desk_safety/confirm_liquid std_srvs/srv/SetBool \"{{data: {'true' if val else 'false'}}}\""
        elif name == "confirm_sharp":
            cmd = f"ros2 service call /desk_safety/confirm_sharp std_srvs/srv/SetBool \"{{data: {'true' if val else 'false'}}}\""
        elif name == "toggle_occlusion":
            cmd = f"ros2 service call /desk_safety/toggle_occlusion std_srvs/srv/SetBool \"{{data: {'true' if val else 'false'}}}\""
        elif name == "rerun":
            cmd = "ros2 service call /desk_safety/rerun std_srvs/srv/Trigger \"{}\""
        else:
            return {"ok": False, "error": f"未知服务：{name}"}
        ros_setup = _detect_ros_setup()
        full = f"source {ros_setup} && source {ROS2_WS}/install/setup.bash && {cmd}"
        try:
            res = subprocess.run(["bash", "-c", full], capture_output=True, text=True, timeout=15)
            out = (res.stdout + res.stderr).strip()
            return {"ok": res.returncode == 0, "output": out[-300:]}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def status(self) -> dict[str, Any]:
        running = self.proc is not None and self.proc.poll() is None
        return {
            "running": running,
            "pid": self.proc.pid if running and self.proc else None,
            "scene": self.scene,
            "use_vlm": self.use_vlm,
            "logs": list(self.logs)[-60:],
        }


MANAGER = ROS2Manager()


class PanelHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def _json(self, data: dict[str, Any], code: int = 200):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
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
        if self.path == "/api/init":
            self._json({
                "scenes": SCENES,
                "env": {
                    "protocol": os.environ.get("VLM_PROTOCOL", "chat_completions"),
                    "api_url": os.environ.get("VLM_API_URL", ""),
                    "model": os.environ.get("VLM_MODEL", ""),
                    "has_key": bool(os.environ.get("VLM_API_KEY")),
                },
            })
            return
        if self.path == "/api/status":
            self._json(MANAGER.status())
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or "0")
        body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            payload = {}
        if self.path == "/api/start":
            self._json(MANAGER.start(payload))
            return
        if self.path == "/api/stop":
            self._json(MANAGER.stop())
            return
        if self.path == "/api/service":
            self._json(MANAGER.call_service(str(payload.get("name", "")), payload.get("val")))
            return
        self.send_error(HTTPStatus.NOT_FOUND)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Desk-Safety ROS 2 控制面板")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8777)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)

    server = ThreadingHTTPServer((args.host, args.port), PanelHandler)
    url = f"http://{args.host}:{args.port}/"
    print(f"ROS 2 控制面板已启动：{url}", flush=True)
    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        MANAGER.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
