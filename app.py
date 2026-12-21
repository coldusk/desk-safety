"""桌面机器人安全约束生成 — 本地可视化工作台（纯标准库，支持单图、批量文件夹顺序处理、逐项澄清与按需导出）。

用法：
  python app.py              # 启动本机服务并自动打开浏览器
  python app.py --port 8765  # 指定端口
  python app.py --no-browser # 仅启动服务（用于调试或自动化测试）
"""
import argparse
import base64
import csv
import io
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from main import read_json, task_report
from safety.core import (
    ROOT,
    InputError,
    analyze,
    apply_liquid_clarification,
    get_pending_liquid_target,
)
from safety.preprocess import DEFAULT_MAX_SIDE, HAS_PILLOW, preprocess_image
from safety.provider import ProviderError, recognize
from safety.visualize import render_html

APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
MAX_POST_BYTES = 35 * 1024 * 1024  # 允许上传最高 ~25 MB 原始大图交由预处理压缩
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
DEFAULT_OLLAMA_MODEL = "qwen2.5vl:7b"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}

# 保护环境变量并发修改（仅在调用 recognize 时短暂设置）
_ENV_LOCK = threading.Lock()
# 缓存最近一次单图分析的背景图字节，供 /api/clarify 本地毫秒级重渲染复用
_LAST_IMAGE_LOCK = threading.Lock()
_LAST_IMAGE_BYTES: bytes | None = None
# 批量处理会话缓存（最多保留最近 5 个批次）
_BATCH_LOCK = threading.Lock()
_BATCH_STORE: dict[str, dict] = {}


def _natural_key(name: str):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", name)]


def _save_ui_latest(result: dict, report_md: str, report_html: str) -> str | None:
    try:
        out_dir = APP_DIR / "results"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "ui_latest.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (out_dir / "ui_latest.md").write_text(report_md, encoding="utf-8")
        (out_dir / "ui_latest.html").write_text(report_html, encoding="utf-8")
        return str(out_dir)
    except OSError:
        return None


def _pick_folder_dialog(title: str = "选择文件夹", initial_dir: str = "") -> str:
    """调用系统原生文件夹选择对话框（基于标准库 tkinter），取消返回空字符串。"""
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        raise InputError("当前环境不支持原生文件夹选择框，请直接手动粘贴文件夹路径。") from exc
    root = tk.Tk()
    try:
        root.withdraw()
        try:
            root.attributes("-topmost", True)
        except Exception:
            pass
        kwargs = {"title": title, "parent": root}
        if initial_dir and Path(initial_dir).is_dir():
            kwargs["initialdir"] = initial_dir
        chosen = filedialog.askdirectory(**kwargs)
        return str(Path(chosen)) if chosen else ""
    finally:
        root.destroy()


def _open_folder_in_explorer(folder: str) -> None:
    path = Path(folder)
    if not path.is_dir():
        raise InputError(f"文件夹不存在：{folder}")
    if sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]


def probe_ollama(api_url: str = DEFAULT_OLLAMA_URL, timeout: float = 2.0) -> dict:
    """探测本机 Ollama 服务状态及已安装模型列表。"""
    base = api_url.split("/api/")[0].rstrip("/") if "/api/" in api_url else "http://127.0.0.1:11434"
    tags_url = f"{base}/api/tags"
    try:
        req = urllib.request.Request(tags_url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read(1024 * 1024).decode("utf-8"))
        models = [m["name"] for m in data.get("models", []) if isinstance(m, dict) and m.get("name")]
        has_default = DEFAULT_OLLAMA_MODEL in models
        recommended = DEFAULT_OLLAMA_MODEL if has_default else (models[0] if models else DEFAULT_OLLAMA_MODEL)
        return {"online": True, "models": models, "recommended": recommended, "has_default": has_default}
    except Exception:
        return {"online": False, "models": [], "recommended": DEFAULT_OLLAMA_MODEL, "has_default": False}


def _preset_image_bytes(preset_id: str) -> bytes | None:
    p = ROOT / "data" / "images" / f"{preset_id}.png"
    return p.read_bytes() if p.exists() else None


def _run_vlm_with_env(data_url: str, command: str, cfg: dict):
    protocol = (cfg.get("protocol") or "ollama").strip()
    api_url = (cfg.get("api_url") or DEFAULT_OLLAMA_URL).strip()
    model = (cfg.get("model") or DEFAULT_OLLAMA_MODEL).strip()
    api_key = (cfg.get("api_key") or "").strip()
    timeout = str(cfg.get("timeout") or "180")
    with _ENV_LOCK:
        prev = {k: os.environ.get(k) for k in ("VLM_PROTOCOL", "VLM_API_URL", "VLM_MODEL", "VLM_API_KEY", "VLM_TIMEOUT")}
        try:
            os.environ["VLM_PROTOCOL"] = protocol
            os.environ["VLM_API_URL"] = api_url
            os.environ["VLM_MODEL"] = model
            os.environ["VLM_TIMEOUT"] = timeout
            if api_key:
                os.environ["VLM_API_KEY"] = api_key
            else:
                os.environ.pop("VLM_API_KEY", None)
            return recognize(data_url, command), model
        finally:
            for k, v in prev.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def handle_analyze(payload: dict) -> dict:
    """单图 / 预置分析处理函数。"""
    mode = payload.get("mode", "image")
    command = (payload.get("command") or "").strip()
    if not command or len(command) > 500:
        raise InputError("请输入 1—500 字的中文单步操作指令。")
    use_rules = bool(payload.get("use_rules", True))
    enable_preprocess = bool(payload.get("preprocess", True))
    max_side = max(480, min(4096, int(payload.get("max_side") or DEFAULT_MAX_SIDE)))

    started = time.perf_counter()
    preprocess_info = None
    scene_img_bytes = None
    task_spec = None
    model_used = None

    if mode == "preset":
        preset_id = payload.get("preset_id") or "desk"
        scenes = read_json(ROOT / "data" / "scenes.json")
        selected = next((s for s in scenes if s["id"] == preset_id), None)
        if selected is None:
            raise InputError(f"预置场景 {preset_id} 不存在。")
        scene = selected["scene"]
        source = "preset_annotation"
        scene_img_bytes = _preset_image_bytes(preset_id)
    elif mode == "image":
        raw_b64 = payload.get("image_base64") or ""
        filename = payload.get("filename") or "upload.jpg"
        if "," in raw_b64 and raw_b64.startswith("data:"):
            raw_b64 = raw_b64.split(",", 1)[1]
        if not raw_b64:
            raise InputError("请先上传或拖入一张桌面图片。")
        try:
            raw_bytes = base64.b64decode(raw_b64, validate=False)
        except ValueError as exc:
            raise InputError("上传的图片编码无效，请重新选择图片。") from exc

        proc_bytes, mime, preprocess_info = preprocess_image(
            raw_bytes, filename=filename, max_side=max_side, enabled=enable_preprocess
        )
        scene_img_bytes = proc_bytes
        data_url = f"data:{mime};base64," + base64.b64encode(proc_bytes).decode("ascii")
        (scene, task_spec), model_used = _run_vlm_with_env(data_url, command, payload)
        source = "vlm_inference"
    else:
        raise InputError("不支持的分析模式。")

    result = analyze(scene, command, task_spec, use_rules=use_rules, source=source)
    if model_used:
        result["model"] = model_used
    if preprocess_info and preprocess_info.get("applied"):
        result["image_preprocess"] = preprocess_info
    result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 2)

    report_md = task_report(result)
    report_html = render_html(result, scene_img_bytes)
    with _LAST_IMAGE_LOCK:
        global _LAST_IMAGE_BYTES
        _LAST_IMAGE_BYTES = scene_img_bytes

    saved_dir = _save_ui_latest(result, report_md, report_html)
    return {
        "ok": True,
        "result": result,
        "markdown": report_md,
        "html": report_html,
        "preprocess": preprocess_info,
        "pending_liquid": get_pending_liquid_target(result),
        "saved_dir": saved_dir,
    }


def handle_clarify(payload: dict) -> dict:
    """单图本地毫秒级人工澄清重算。"""
    scene = payload.get("scene")
    command = (payload.get("command") or "").strip()
    object_id = (payload.get("object_id") or "").strip()
    contains_liquid = payload.get("contains_liquid")
    if not isinstance(scene, dict) or not command or not object_id:
        raise InputError("缺少澄清所需的场景、指令或目标物体 ID。")
    if type(contains_liquid) is not bool:
        raise InputError("contains_liquid 必须为 true 或 false。")

    use_rules = bool(payload.get("use_rules", True))
    source = payload.get("source") or "vlm_inference"
    model_used = payload.get("model")
    preprocess_info = payload.get("preprocess")
    preset_id = payload.get("preset_id")
    prev_notes = list(payload.get("human_clarifications") or [])

    started = time.perf_counter()
    clarified_scene, note = apply_liquid_clarification(scene, object_id, contains_liquid)
    result = analyze(clarified_scene, command, None, use_rules=use_rules, source=source)
    if model_used:
        result["model"] = model_used
    if preprocess_info and preprocess_info.get("applied"):
        result["image_preprocess"] = preprocess_info
    result["human_clarifications"] = prev_notes + [note]
    result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 2)

    with _LAST_IMAGE_LOCK:
        scene_img_bytes = _LAST_IMAGE_BYTES
    if scene_img_bytes is None and preset_id:
        scene_img_bytes = _preset_image_bytes(preset_id)

    report_md = task_report(result)
    report_html = render_html(result, scene_img_bytes)
    saved_dir = _save_ui_latest(result, report_md, report_html)
    return {
        "ok": True,
        "result": result,
        "markdown": report_md,
        "html": report_html,
        "preprocess": preprocess_info,
        "pending_liquid": get_pending_liquid_target(result),
        "saved_dir": saved_dir,
    }


# ---------------- 批量文件夹顺序处理 API ----------------

def handle_batch_scan(payload: dict) -> dict:
    folder_str = (payload.get("folder") or "").strip().strip('"')
    if not folder_str:
        raise InputError("请先选择或输入待测试图片文件夹路径。")
    folder = Path(folder_str)
    if not folder.is_dir():
        raise InputError(f"文件夹不存在或无法访问：{folder_str}")

    files = sorted(
        [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS],
        key=lambda p: _natural_key(p.name),
    )
    if not files:
        raise InputError("该文件夹下未找到支持的图片文件（JPG/PNG/WebP/BMP）。")

    batch_id = uuid.uuid4().hex[:12]
    items = {}
    order = []
    out_items = []
    width = max(2, len(str(len(files))))
    for idx, fpath in enumerate(files, start=1):
        item_id = f"{idx:0{width}d}"
        size_bytes = fpath.stat().st_size
        rec = {
            "id": item_id,
            "index": idx,
            "filename": fpath.name,
            "path": str(fpath.resolve()),
            "size_bytes": size_bytes,
            "command": "",
            "state": "pending",
            "result": None,
            "markdown": None,
            "html": None,
            "preprocess": None,
            "pending_liquid": None,
            "scene_img_bytes": None,
            "error": None,
        }
        items[item_id] = rec
        order.append(item_id)
        out_items.append({
            "id": item_id,
            "index": idx,
            "filename": fpath.name,
            "size_bytes": size_bytes,
            "thumb_url": f"/api/batch/thumb?batch_id={batch_id}&item_id={item_id}",
        })

    with _BATCH_LOCK:
        _BATCH_STORE[batch_id] = {
            "batch_id": batch_id,
            "folder": str(folder.resolve()),
            "order": order,
            "items": items,
            "created_at": time.time(),
        }
        # 仅保留最近 5 个批次防止内存增长
        if len(_BATCH_STORE) > 5:
            oldest = sorted(_BATCH_STORE.items(), key=lambda kv: kv[1]["created_at"])[0][0]
            if oldest != batch_id:
                _BATCH_STORE.pop(oldest, None)

    default_export = str(APP_DIR / "results" / f"batch_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    return {
        "ok": True,
        "batch_id": batch_id,
        "folder": str(folder.resolve()),
        "count": len(out_items),
        "items": out_items,
        "default_export_dir": default_export,
    }


def _get_batch_item(batch_id: str, item_id: str) -> tuple[dict, dict]:
    with _BATCH_LOCK:
        batch = _BATCH_STORE.get(batch_id)
        if not batch:
            raise InputError("批量会话不存在或已过期，请重新扫描文件夹。")
        item = batch["items"].get(item_id)
        if not item:
            raise InputError(f"未找到批量项 {item_id}。")
        return batch, item


def make_thumbnail_bytes(image_path: str, max_side: int = 160) -> tuple[bytes, str]:
    p = Path(image_path)
    raw = p.read_bytes()
    if HAS_PILLOW:
        from PIL import Image, ImageOps
        with Image.open(io.BytesIO(raw)) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail((max_side, max_side))
            if img.mode != "RGB":
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=75)
            return buf.getvalue(), "image/jpeg"
    mime = "image/png" if p.suffix.lower() == ".png" else "image/jpeg"
    return raw, mime


def handle_batch_analyze_item(payload: dict) -> dict:
    batch_id = (payload.get("batch_id") or "").strip()
    item_id = (payload.get("item_id") or "").strip()
    command = (payload.get("command") or "").strip()
    if not command or len(command) > 500:
        raise InputError("请为该图片输入 1—500 字的中文单步操作指令。")
    use_rules = bool(payload.get("use_rules", True))
    enable_preprocess = bool(payload.get("preprocess", True))
    max_side = max(480, min(4096, int(payload.get("max_side") or DEFAULT_MAX_SIDE)))

    _, item = _get_batch_item(batch_id, item_id)
    fpath = Path(item["path"])
    if not fpath.is_file():
        raise InputError(f"图片文件已不存在：{item['filename']}")

    started = time.perf_counter()
    try:
        raw_bytes = fpath.read_bytes()
        proc_bytes, mime, preprocess_info = preprocess_image(
            raw_bytes, filename=item["filename"], max_side=max_side, enabled=enable_preprocess
        )
        data_url = f"data:{mime};base64," + base64.b64encode(proc_bytes).decode("ascii")
        (scene, task_spec), model_used = _run_vlm_with_env(data_url, command, payload)
        result = analyze(scene, command, task_spec, use_rules=use_rules, source="vlm_inference")
        result["model"] = model_used
        if preprocess_info and preprocess_info.get("applied"):
            result["image_preprocess"] = preprocess_info
        result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 2)

        report_md = task_report(result)
        report_html = render_html(result, proc_bytes)
        pending = get_pending_liquid_target(result)

        with _BATCH_LOCK:
            item.update({
                "command": command,
                "state": "done",
                "result": result,
                "markdown": report_md,
                "html": report_html,
                "preprocess": preprocess_info,
                "pending_liquid": pending,
                "scene_img_bytes": proc_bytes,
                "error": None,
            })

        return {
            "ok": True,
            "item_id": item_id,
            "filename": item["filename"],
            "result": result,
            "html": report_html,
            "preprocess": preprocess_info,
            "pending_liquid": pending,
        }
    except (InputError, ProviderError, OSError) as exc:
        with _BATCH_LOCK:
            item.update({"command": command, "state": "error", "error": str(exc), "pending_liquid": None})
        raise


def handle_batch_clarify_item(payload: dict) -> dict:
    batch_id = (payload.get("batch_id") or "").strip()
    item_id = (payload.get("item_id") or "").strip()
    contains_liquid = payload.get("contains_liquid")
    if type(contains_liquid) is not bool:
        raise InputError("contains_liquid 必须为 true 或 false。")

    _, item = _get_batch_item(batch_id, item_id)
    prev_result = item.get("result")
    pending = item.get("pending_liquid")
    if not prev_result or not pending:
        raise InputError(f"批量项 {item_id} 当前无需液体状态澄清。")

    started = time.perf_counter()
    clarified_scene, note = apply_liquid_clarification(
        prev_result["scene"], pending["object_id"], contains_liquid
    )
    result = analyze(
        clarified_scene,
        prev_result["command"],
        None,
        use_rules=prev_result.get("rules_enabled", True),
        source=prev_result.get("source", "vlm_inference"),
    )
    if prev_result.get("model"):
        result["model"] = prev_result["model"]
    if item.get("preprocess") and item["preprocess"].get("applied"):
        result["image_preprocess"] = item["preprocess"]
    result["human_clarifications"] = list(prev_result.get("human_clarifications") or []) + [note]
    result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 2)

    report_md = task_report(result)
    report_html = render_html(result, item.get("scene_img_bytes"))
    new_pending = get_pending_liquid_target(result)

    with _BATCH_LOCK:
        item.update({
            "state": "done",
            "result": result,
            "markdown": report_md,
            "html": report_html,
            "pending_liquid": new_pending,
            "error": None,
        })

    return {
        "ok": True,
        "item_id": item_id,
        "filename": item["filename"],
        "result": result,
        "html": report_html,
        "pending_liquid": new_pending,
    }


def _safe_stem(filename: str) -> str:
    stem = Path(filename).stem
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", stem).strip(" .")
    return cleaned or "image"


def handle_batch_export(payload: dict) -> dict:
    batch_id = (payload.get("batch_id") or "").strip()
    output_dir_str = (payload.get("output_dir") or "").strip().strip('"')
    formats = set(payload.get("formats") or [])
    only_statuses = set(payload.get("only_statuses") or [])

    if not output_dir_str:
        raise InputError("请指定批量保存的目标文件夹路径。")
    if not formats:
        raise InputError("请至少勾选一种需要导出的内容（HTML / JSON / Markdown / 汇总表）。")

    with _BATCH_LOCK:
        batch = _BATCH_STORE.get(batch_id)
        if not batch:
            raise InputError("批量会话不存在或已过期，请重新扫描文件夹。")
        ordered_items = [batch["items"][iid] for iid in batch["order"]]

    out_dir = Path(output_dir_str)
    out_dir.mkdir(parents=True, exist_ok=True)

    exported_files = []
    summary_rows = []
    matched_count = 0

    for item in ordered_items:
        res = item.get("result")
        if item["state"] == "pending":
            continue
        status = res["status"] if res else "error"
        if only_statuses and status not in only_statuses:
            continue
        matched_count += 1
        prefix = f"{item['id']}_{_safe_stem(item['filename'])}"

        if res is not None:
            if "html" in formats and item.get("html"):
                p = out_dir / f"{prefix}.html"
                p.write_text(item["html"], encoding="utf-8")
                exported_files.append(p.name)
            if "json" in formats:
                p = out_dir / f"{prefix}.json"
                p.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                exported_files.append(p.name)
            if "md" in formats and item.get("markdown"):
                p = out_dir / f"{prefix}.md"
                p.write_text(item["markdown"], encoding="utf-8")
                exported_files.append(p.name)
            t = res["task"]
            summary_rows.append({
                "index": item["id"],
                "filename": item["filename"],
                "command": res["command"],
                "status": res["status"],
                "action": t["action"],
                "target_id": t["target_id"] or "",
                "destination_id": t["destination_id"] or "",
                "direction": t["direction"] or "",
                "constraints_count": len(res["constraints"]),
                "rules": ",".join(sorted({c["rule_id"] for c in res["constraints"]})),
                "clarifications": "；".join(res.get("clarifications") or []),
                "blocked_reasons": "；".join(res.get("blocked_reasons") or []),
                "human_clarifications": "；".join(res.get("human_clarifications") or []),
                "elapsed_ms": res.get("elapsed_ms", ""),
                "error": "",
            })
        else:
            summary_rows.append({
                "index": item["id"],
                "filename": item["filename"],
                "command": item.get("command", ""),
                "status": "error",
                "action": "",
                "target_id": "",
                "destination_id": "",
                "direction": "",
                "constraints_count": 0,
                "rules": "",
                "clarifications": "",
                "blocked_reasons": "",
                "human_clarifications": "",
                "elapsed_ms": "",
                "error": item.get("error", ""),
            })

    if matched_count == 0:
        raise InputError("没有符合导出条件的已完成结果，请先运行批量分析或调整状态筛选。")

    if "summary_csv" in formats:
        p = out_dir / "batch_summary.csv"
        with p.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
            writer.writeheader()
            writer.writerows(summary_rows)
        exported_files.append(p.name)

    if "summary_md" in formats:
        p = out_dir / "batch_summary.md"
        counts = {"ready_for_review": 0, "needs_clarification": 0, "blocked": 0, "error": 0}
        for r in summary_rows:
            counts[r["status"]] = counts.get(r["status"], 0) + 1
        md_lines = [
            "# 批量桌面安全分析汇总报告",
            "",
            f"- 导出时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"- 源文件夹：`{batch['folder']}`",
            f"- 导出条数：{len(summary_rows)}（待审核 {counts['ready_for_review']} / 待澄清 {counts['needs_clarification']} / 被阻止 {counts['blocked']} / 失败 {counts['error']}）",
            "",
            "| 序号 | 图片文件 | 指令 | 状态 | 目标 → 目的地 | 触发规则 | 人工澄清 | 耗时 ms |",
            "|---|---|---|---|---|---|---|---:|",
        ]
        for r in summary_rows:
            td = f"{r['target_id'] or '—'} → {r['destination_id'] or '—'}"
            md_lines.append(
                f"| {r['index']} | {r['filename']} | {r['command']} | {r['status']} | {td} | "
                f"{r['rules'] or '—'} | {r['human_clarifications'] or '—'} | {r['elapsed_ms'] or '—'} |"
            )
        p.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
        exported_files.append(p.name)

    return {
        "ok": True,
        "output_dir": str(out_dir.resolve()),
        "item_count": matched_count,
        "file_count": len(exported_files),
        "files": exported_files,
    }


UI_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>桌面机器人安全约束生成助手</title>
<style>
:root{--bg:#f3f5f9;--card:#fff;--ink:#1a2233;--muted:#647084;--line:#dfe5ef;--accent:#2f6fed;--ok:#1f9d55;--warn:#c77700;--err:#d63638;}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;background:var(--bg);color:var(--ink);height:100vh;display:flex;flex-direction:column}
header{background:#fff;border-bottom:1px solid var(--line);padding:11px 20px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:10px}
.brand h1{font-size:17px;margin:0}
.pill{font-size:12px;padding:3px 10px;border-radius:999px;border:1px solid var(--line);background:#f7f9fc;color:var(--muted)}
.pill.ok{background:#e7f6ee;color:var(--ok);border-color:#b5e4ca}
.pill.warn{background:#fff4e2;color:var(--warn);border-color:#f3d29b}
.pill.err{background:#fdeeee;color:var(--err);border-color:#f4c2c2}
.hdr-actions{display:flex;gap:8px;align-items:center}
button{font:inherit;cursor:pointer;border:1px solid var(--line);background:#fff;color:var(--ink);padding:6px 12px;border-radius:8px;font-size:13px;transition:.15s}
button:hover:not(:disabled){background:#f4f7fb}
button:disabled{opacity:.55;cursor:not-allowed}
button.primary{background:var(--accent);color:#fff;border-color:var(--accent);font-weight:600;padding:10px 14px;font-size:14px;width:100%}
button.primary:hover:not(:disabled){background:#235cd1}
button.danger{color:var(--err);border-color:#f3c2c2}
button.sm{padding:5px 9px;font-size:12px}
.guide{background:#fffaf0;border-bottom:1px solid #f2d9a8;padding:12px 20px;font-size:13px;display:none}
.guide.show{display:block}
.guide code{background:#f3ead6;padding:1px 6px;border-radius:4px;font-family:Consolas,monospace}
.main{flex:1;display:grid;grid-template-columns:440px 1fr;min-height:0}
@media(max-width:960px){.main{grid-template-columns:1fr;height:auto}}
.left{background:#fff;border-right:1px solid var(--line);padding:14px;overflow-y:auto;display:flex;flex-direction:column;gap:12px}
.right{display:flex;flex-direction:column;min-height:0;background:var(--bg)}
.tabs{display:grid;grid-template-columns:1fr 1.15fr 1fr;gap:5px;background:#f0f3f8;padding:4px;border-radius:10px}
.tab{border:none;background:transparent;padding:7px 4px;border-radius:7px;font-weight:600;font-size:12.5px;color:var(--muted)}
.tab.active{background:#fff;color:var(--accent);box-shadow:0 1px 3px rgba(0,0,0,.08)}
.field label{display:block;font-size:12px;font-weight:600;color:var(--muted);margin-bottom:4px}
input[type=text],input[type=password],input[type=number],select,textarea{width:100%;padding:7px 9px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:13px;background:#fff}
textarea{resize:vertical;min-height:60px}
.input-row{display:flex;gap:6px;align-items:center}
.input-row input{flex:1}
.dropzone{border:2px dashed #b9c6db;border-radius:12px;padding:14px;text-align:center;background:#f9fbfe;cursor:pointer;transition:.15s}
.dropzone.drag{border-color:var(--accent);background:#eef4ff}
.dropzone img{max-width:100%;max-height:170px;border-radius:8px;margin-top:8px;display:none}
.drop-meta{font-size:12px;color:var(--muted);margin-top:6px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.chip{font-size:12px;padding:3px 9px;border-radius:999px;background:#f0f4fb;color:#2f5597;border:1px solid #d5e2f7;cursor:pointer}
.chip:hover{background:#e2ecfc}
details{border:1px solid var(--line);border-radius:10px;padding:8px 11px;background:#fafbfd}
summary{font-size:13px;font-weight:600;cursor:pointer;color:var(--ink)}
.cfg-grid{display:grid;gap:8px;margin-top:9px}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.check{display:flex;align-items:center;gap:6px;font-size:12.5px;cursor:pointer}
.banner{padding:9px 11px;border-radius:8px;font-size:12px;display:none;line-height:1.5}
.banner.info{background:#eef5ff;border:1px solid #c5dcfb;color:#1e4e9b;display:block}
.banner.ok{background:#e7f6ee;border:1px solid #b5e4ca;color:#1b6e42;display:block}
.banner.err{background:#fdeeee;border:1px solid #f4c2c2;color:#a61d24;display:block}
.clarify-card{display:none;border:1px solid #f0c987;background:#fffaf0;border-radius:10px;padding:11px;font-size:12.5px;line-height:1.5}
.clarify-card.show{display:block}
.clarify-card h3{margin:0 0 5px;font-size:13px;color:#9a5b00}
.clarify-btns{display:grid;grid-template-columns:1fr 1fr;gap:7px;margin-top:9px}
.clarify-btns.three{grid-template-columns:1fr 1fr 0.7fr}
.clarify-btns button{font-weight:600;padding:7px 8px;font-size:12.5px}
.btn-liquid{background:#e8f2ff;border-color:#9fc5f8;color:#1a56b0}
.btn-liquid:hover:not(:disabled){background:#d7e9ff}
.btn-empty{background:#edf7f1;border-color:#a5d8bc;color:#1c6f43}
.btn-empty:hover:not(:disabled){background:#dcf1e5}
.batch-list{border:1px solid var(--line);border-radius:10px;max-height:260px;overflow-y:auto;background:#fafbfd}
.bitem{padding:8px 10px;border-bottom:1px solid var(--line);display:flex;flex-direction:column;gap:6px}
.bitem:last-child{border-bottom:none}
.bitem.active{background:#eef4ff}
.bhead{display:flex;align-items:center;gap:8px;cursor:pointer}
.bthumb{width:44px;height:34px;object-fit:cover;border-radius:5px;border:1px solid var(--line);background:#e9edf5;flex-shrink:0}
.bmeta{flex:1;min-width:0}
.bname{font-size:12.5px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bsub{font-size:11px;color:var(--muted)}
.bprog{height:7px;background:#e8edf5;border-radius:999px;overflow:hidden;display:none}
.bprog.show{display:block}
.bprog-bar{height:100%;background:var(--accent);width:0%;transition:width .25s}
.export-box{border:1px solid var(--line);border-radius:10px;padding:11px;background:#f9fbfe;display:flex;flex-direction:column;gap:8px}
.export-box h3{margin:0;font-size:13px;color:var(--ink)}
.chk-grid{display:grid;grid-template-columns:1fr 1fr;gap:6px}
.toolbar{background:#fff;border-bottom:1px solid var(--line);padding:10px 16px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.toolbar .title{font-size:13px;font-weight:600;color:var(--muted)}
.toolbar .btns{display:flex;gap:8px;flex-wrap:wrap}
.viewer{flex:1;position:relative;min-height:420px}
.viewer iframe{width:100%;height:100%;border:none;background:#f6f7f9}
.placeholder{position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;color:var(--muted);text-align:center;padding:30px}
.placeholder h2{font-size:18px;margin:0 0 8px;color:var(--ink)}
.spinner{display:inline-block;width:13px;height:13px;border:2px solid rgba(255,255,255,.4);border-top-color:#fff;border-radius:50%;animation:spin .8s linear infinite;vertical-align:-2px;margin-right:6px}
@keyframes spin{to{transform:rotate(360deg)}}
</style>
</head>
<body>
<header>
  <div class="brand">
    <h1>🤖 桌面机器人任务解析与安全约束助手</h1>
    <span id="ollamaPill" class="pill">检测本地 Ollama 中...</span>
  </div>
  <div class="hdr-actions">
    <button onclick="toggleGuide()">📖 Ollama 安装配置教程</button>
    <button onclick="refreshStatus()">🔄 刷新模型</button>
    <button class="danger" onclick="shutdownApp()">退出服务</button>
  </div>
</header>

<div id="guideBox" class="guide">
  <strong>新电脑 / 迁移后首次使用指南（已装 Ollama 可跳过）：</strong><br>
  1. 前往 <code>https://ollama.com</code> 下载安装 Ollama（若 C 盘空间紧张，可先在系统环境变量设置 <code>OLLAMA_MODELS=D:\OllamaModels</code> 再拉取模型）。<br>
  2. 打开命令行执行：<code>ollama pull qwen2.5vl:7b</code>（约 6 GB，完成后启动 Ollama）。<br>
  3. 点击上方「🔄 刷新模型」即可自动识别；若暂未安装 Ollama，可先切换到「🧪 离线预置」体验完整规则与可视化。
</div>

<div class="main">
  <aside class="left">
    <div class="tabs">
      <button id="tabImage" class="tab active" onclick="setMode('image')">📷 单图识别</button>
      <button id="tabBatch" class="tab" onclick="setMode('batch')">📂 批量文件夹</button>
      <button id="tabPreset" class="tab" onclick="setMode('preset')">🧪 离线预置</button>
    </div>

    <!-- 单图 / 预置区 -->
    <div id="singlePane" style="display:flex;flex-direction:column;gap:12px">
      <div id="imageSection" class="field">
        <label>上传桌面照片（支持 JPG / PNG / WebP / BMP，超大图片自动压缩）</label>
        <div id="dropzone" class="dropzone" onclick="document.getElementById('fileInput').click()">
          <div id="dropHint">点击选择图片，或将桌面照片拖拽到此处</div>
          <img id="previewImg" alt="预览">
          <div id="fileMeta" class="drop-meta"></div>
        </div>
        <input id="fileInput" type="file" accept="image/*" style="display:none">
      </div>

      <div id="presetSection" class="field" style="display:none">
        <label>选择预置测试场景</label>
        <select id="presetSelect" onchange="onPresetChange()"></select>
      </div>

      <div class="field">
        <label>中文单步操作指令</label>
        <textarea id="cmdInput" placeholder="例如：把白色陶瓷水杯放到电脑左边">把水杯放到电脑左边</textarea>
        <div class="chips">
          <span class="chip" onclick="setCmd('把水杯放到电脑左边')">把水杯放到电脑左边</span>
          <span class="chip" onclick="setCmd('把水杯放到电脑上方')">把水杯放到电脑上方</span>
          <span class="chip" onclick="setCmd('把白色水杯放到插线板上方')">把白色水杯放到插线板上方</span>
          <span class="chip" onclick="setCmd('触碰插线板')">触碰插线板</span>
          <span class="chip" onclick="setCmd('拿起黑色水瓶')">拿起黑色水瓶</span>
        </div>
      </div>

      <button id="runBtn" class="primary" onclick="runAnalyze()">🚀 开始分析</button>
      <div id="statusBanner" class="banner"></div>
      <div id="clarifyCard" class="clarify-card">
        <h3>💬 需要人工澄清：容器液体状态未知</h3>
        <div id="clarifyDesc"></div>
        <div class="clarify-btns">
          <button class="btn-liquid" onclick="submitClarify(true)">💧 确认：含液体</button>
          <button class="btn-empty" onclick="submitClarify(false)">🫙 确认：空容器</button>
        </div>
      </div>
    </div>

    <!-- 批量文件夹顺序处理区 -->
    <div id="batchPane" style="display:none;flex-direction:column;gap:11px">
      <div class="field">
        <label>1. 指定待测试图片文件夹</label>
        <div class="input-row">
          <input id="batchFolderInput" type="text" placeholder="点击「浏览」或粘贴文件夹路径，如 data/photos">
          <button class="sm" onclick="pickFolderInto('batchFolderInput', true)">浏览</button>
          <button class="sm" onclick="scanBatchFolder()">扫描</button>
        </div>
      </div>

      <div id="batchQueueSection" style="display:none;flex-direction:column;gap:9px">
        <div class="field">
          <label>2. 逐张输入指令（可先一键填入统一指令再逐条微调）</label>
          <div class="input-row">
            <input id="batchDefaultCmd" type="text" value="把水杯放到电脑左边" placeholder="输入统一默认指令">
            <button class="sm" onclick="fillAllBatchCmds()">一键填入</button>
          </div>
        </div>

        <div id="batchList" class="batch-list"></div>

        <div id="batchProgWrap" class="bprog"><div id="batchProgBar" class="bprog-bar"></div></div>
        <div class="input-row">
          <button id="batchRunBtn" class="primary" onclick="runBatchQueue()">🚀 开始顺序批量分析</button>
          <button id="batchStopBtn" class="danger" style="display:none;white-space:nowrap" onclick="stopBatchQueue()">⏹ 停止</button>
        </div>
      </div>

      <div id="batchBanner" class="banner"></div>

      <!-- 3. 逐个交互澄清引导卡 -->
      <div id="batchClarifyCard" class="clarify-card">
        <h3 id="batchClarifyTitle">💬 批量逐项澄清</h3>
        <div id="batchClarifyDesc"></div>
        <div class="clarify-btns three">
          <button class="btn-liquid" onclick="submitBatchClarify(true)">💧 含液体</button>
          <button class="btn-empty" onclick="submitBatchClarify(false)">🫙 空容器</button>
          <button onclick="skipBatchClarify()">⏭ 跳过</button>
        </div>
      </div>

      <!-- 4. 按需批量导出到指定文件夹 -->
      <div id="batchExportBox" class="export-box" style="display:none">
        <h3>📦 批量保存到指定文件夹</h3>
        <div class="input-row">
          <input id="exportDirInput" type="text" placeholder="选择或输入导出目标文件夹">
          <button class="sm" onclick="pickFolderInto('exportDirInput', false)">浏览</button>
        </div>
        <div class="chk-grid">
          <label class="check"><input type="checkbox" id="expHtml" checked> HTML 可视化报告</label>
          <label class="check"><input type="checkbox" id="expJson" checked> 结构化 JSON</label>
          <label class="check"><input type="checkbox" id="expMd" checked> Markdown 报告</label>
          <label class="check"><input type="checkbox" id="expCsv" checked> 批量汇总表 CSV</label>
          <label class="check"><input type="checkbox" id="expSumMd" checked> 汇总报告 MD</label>
        </div>
        <div class="field">
          <label>导出状态筛选</label>
          <select id="expStatusFilter">
            <option value="">导出全部已完成结果</option>
            <option value="ready_for_review">仅导出：待审核 (ready_for_review)</option>
            <option value="blocked">仅导出：被阻止 (blocked)</option>
            <option value="needs_clarification">仅导出：待澄清 (needs_clarification)</option>
          </select>
        </div>
        <div class="input-row">
          <button id="batchExportBtn" class="primary" onclick="exportBatch()">💾 批量保存到指定文件夹</button>
          <button id="openExportBtn" class="sm" style="display:none;white-space:nowrap" onclick="openExportFolder()">📂 打开目录</button>
        </div>
      </div>
    </div>

    <!-- 共享模型与预处理设置 -->
    <details id="cfgDetails">
      <summary>⚙️ 模型与图片预处理设置（单图 / 批量共用）</summary>
      <div class="cfg-grid">
        <div class="row2">
          <div class="field">
            <label>服务协议</label>
            <select id="protocolSel">
              <option value="ollama" selected>本机 Ollama</option>
              <option value="chat_completions">OpenAI 兼容 API</option>
            </select>
          </div>
          <div class="field">
            <label>视觉模型名</label>
            <input id="modelInput" list="modelList" value="qwen2.5vl:7b">
            <datalist id="modelList"></datalist>
          </div>
        </div>
        <div class="field">
          <label>接口地址 (VLM_API_URL)</label>
          <input id="urlInput" type="text" value="http://127.0.0.1:11434/api/chat">
        </div>
        <div class="row2">
          <div class="field">
            <label>API Key（本机 Ollama 留空）</label>
            <input id="keyInput" type="password" placeholder="云端服务必填">
          </div>
          <div class="field">
            <label>最大边长上限 (px)</label>
            <input id="maxSideInput" type="number" value="1600" min="480" max="4096" step="100">
          </div>
        </div>
        <label class="check"><input id="preprocessChk" type="checkbox" checked> 自动预处理大图（超 5.5 MB / 超分辨率 / EXIF 矫正）</label>
        <label class="check"><input id="rulesChk" type="checkbox" checked> 启用安全规则库（取消勾选仅用于消融对照）</label>
      </div>
    </details>
  </aside>

  <section class="right">
    <div class="toolbar">
      <span id="resultTitle" class="title">分析结果预览（等待运行）</span>
      <div class="btns">
        <button id="dlHtml" disabled onclick="downloadFile('html')">下载当前 HTML</button>
        <button id="dlJson" disabled onclick="downloadFile('json')">下载当前 JSON</button>
        <button id="dlMd" disabled onclick="downloadFile('md')">下载当前 MD</button>
        <button id="openTab" disabled onclick="openInNewTab()">新窗口查看</button>
      </div>
    </div>
    <div class="viewer">
      <div id="placeholder" class="placeholder">
        <h2>选择图片与指令，一键生成安全约束报告</h2>
        <p>支持单张拖拽识别、<strong>批量文件夹顺序处理 + 逐项澄清 + 按需保存</strong>，以及离线预置场景演示。</p>
      </div>
      <iframe id="resultFrame" style="display:none"></iframe>
    </div>
  </section>
</div>

<script>
let currentMode = 'image';
let uploadedDataUrl = '';
let uploadedName = '';
let presetsData = [];
let lastOutput = null;

// 批量状态
let batchId = '';
let batchItems = [];
let batchRunning = false;
let batchStopRequested = false;
let batchClarifyItemId = '';
let batchSkippedClarify = new Set();
let lastExportDir = '';

function setMode(m) {
  currentMode = m;
  document.getElementById('tabImage').classList.toggle('active', m === 'image');
  document.getElementById('tabBatch').classList.toggle('active', m === 'batch');
  document.getElementById('tabPreset').classList.toggle('active', m === 'preset');
  document.getElementById('singlePane').style.display = m === 'batch' ? 'none' : 'flex';
  document.getElementById('batchPane').style.display = m === 'batch' ? 'flex' : 'none';
  if (m !== 'batch') {
    document.getElementById('imageSection').style.display = m === 'image' ? 'block' : 'none';
    document.getElementById('presetSection').style.display = m === 'preset' ? 'block' : 'none';
    if (m === 'preset') onPresetChange();
  }
}

function setCmd(text) { document.getElementById('cmdInput').value = text; }
function toggleGuide() { document.getElementById('guideBox').classList.toggle('show'); }
function fmtBytes(n) { return n >= 1048576 ? (n / 1048576).toFixed(2) + ' MB' : (n / 1024).toFixed(1) + ' KB'; }

function showBanner(type, text, elId = 'statusBanner') {
  const el = document.getElementById(elId);
  el.className = 'banner ' + type;
  el.textContent = text;
}

function onPresetChange() {
  const id = document.getElementById('presetSelect').value;
  const p = presetsData.find(x => x.id === id);
  if (p && p.commands && p.commands.length) document.getElementById('cmdInput').value = p.commands[0];
}

function getCommonCfg() {
  return {
    protocol: document.getElementById('protocolSel').value,
    api_url: document.getElementById('urlInput').value.trim(),
    model: document.getElementById('modelInput').value.trim(),
    api_key: document.getElementById('keyInput').value.trim(),
    max_side: parseInt(document.getElementById('maxSideInput').value || '1600', 10),
    preprocess: document.getElementById('preprocessChk').checked,
    use_rules: document.getElementById('rulesChk').checked,
  };
}

async function refreshStatus() {
  const pill = document.getElementById('ollamaPill');
  pill.className = 'pill';
  pill.textContent = '检测本地 Ollama 中...';
  try {
    const res = await fetch('/api/status');
    const data = await res.json();
    presetsData = data.presets || [];
    const sel = document.getElementById('presetSelect');
    sel.innerHTML = presetsData.map(p => `<option value="${p.id}">${p.title} (${p.id})</option>`).join('');
    document.getElementById('modelList').innerHTML = (data.ollama.models || []).map(m => `<option value="${m}">`).join('');
    if (data.ollama.online) {
      if (data.ollama.models.length > 0) {
        pill.className = 'pill ok';
        pill.textContent = `Ollama 已连接 · ${data.ollama.models.length} 个模型 (${data.ollama.recommended})`;
        if (!document.getElementById('modelInput').value || data.ollama.has_default) {
          document.getElementById('modelInput').value = data.ollama.recommended;
        }
      } else {
        pill.className = 'pill warn';
        pill.textContent = 'Ollama 已启动，但尚未拉取视觉模型';
        document.getElementById('guideBox').classList.add('show');
      }
    } else {
      pill.className = 'pill warn';
      pill.textContent = '未检测到本地 Ollama（可使用离线预置或按教程启动）';
      document.getElementById('guideBox').classList.add('show');
    }
  } catch (e) {
    pill.className = 'pill warn';
    pill.textContent = '状态检测失败';
  }
}

function showPreviewHtml(html, title, outputObj) {
  lastOutput = outputObj;
  document.getElementById('placeholder').style.display = 'none';
  const frame = document.getElementById('resultFrame');
  frame.style.display = 'block';
  frame.srcdoc = html;
  document.getElementById('resultTitle').textContent = title;
  for (const id of ['dlHtml', 'dlJson', 'dlMd', 'openTab']) document.getElementById(id).disabled = !outputObj;
}

function renderResult(data, bannerType, msg) {
  showBanner(bannerType, msg);
  showPreviewHtml(data.html, `最新结果 · ${data.result.command}（${data.result.status}）`, data);
  const card = document.getElementById('clarifyCard');
  if (data.pending_liquid) {
    const p = data.pending_liquid;
    document.getElementById('clarifyDesc').textContent =
      `目标 ${p.object_id} (${p.category}) 无法仅凭图像确认是否含液体，因此暂未生成建议步骤。请现场确认（无需重新调用模型，立即重算）：`;
    card.classList.add('show');
  } else {
    card.classList.remove('show');
  }
}

function handleFile(file) {
  if (!file) return;
  uploadedName = file.name;
  const reader = new FileReader();
  reader.onload = () => {
    uploadedDataUrl = reader.result;
    const img = document.getElementById('previewImg');
    img.src = uploadedDataUrl;
    img.style.display = 'inline-block';
    document.getElementById('dropHint').textContent = '点击或拖拽更换图片';
    document.getElementById('fileMeta').textContent = `${file.name} · ${fmtBytes(file.size)}` + (file.size > 5.5 * 1048576 ? '（超过 5.5 MB，分析时将自动压缩）' : '');
  };
  reader.readAsDataURL(file);
}

const dz = document.getElementById('dropzone');
document.getElementById('fileInput').addEventListener('change', e => handleFile(e.target.files[0]));
dz.addEventListener('dragover', e => { e.preventDefault(); dz.classList.add('drag'); });
dz.addEventListener('dragleave', () => dz.classList.remove('drag'));
dz.addEventListener('drop', e => { e.preventDefault(); dz.classList.remove('drag'); handleFile(e.dataTransfer.files[0]); });

async function runAnalyze() {
  const cmd = document.getElementById('cmdInput').value.trim();
  if (!cmd) { showBanner('err', '请输入中文操作指令。'); return; }
  if (currentMode === 'image' && !uploadedDataUrl) { showBanner('err', '请先选择或拖入一张桌面照片。'); return; }
  const btn = document.getElementById('runBtn');
  btn.disabled = true;
  const t0 = Date.now();
  const timer = setInterval(() => { btn.innerHTML = `<span class="spinner"></span>正在分析中... (${((Date.now() - t0) / 1000).toFixed(1)}s)`; }, 200);
  showBanner('info', currentMode === 'image' ? '正在预处理图片并调用视觉模型推理，请稍候...' : '正在运行离线规则分析...');
  try {
    const body = Object.assign({
      mode: currentMode, command: cmd,
      preset_id: document.getElementById('presetSelect').value,
      image_base64: currentMode === 'image' ? uploadedDataUrl : '',
      filename: uploadedName,
    }, getCommonCfg());
    const res = await fetch('/api/analyze', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const data = await res.json();
    if (!res.ok || !data.ok) { showBanner('err', '分析失败：' + (data.error || '未知错误')); return; }
    const pre = data.preprocess;
    let msg = `分析完成（耗时 ${data.result.elapsed_ms} ms，状态：${data.result.status}）`;
    if (pre && pre.applied && pre.steps && pre.steps.length) msg += ' | 图片预处理：' + pre.steps.join(' → ');
    renderResult(data, 'info', msg);
  } catch (e) {
    showBanner('err', '请求本地服务失败：' + e.message);
  } finally {
    clearInterval(timer);
    btn.disabled = false;
    btn.textContent = '🚀 开始分析';
  }
}

async function submitClarify(hasLiquid) {
  if (!lastOutput || !lastOutput.pending_liquid) return;
  const p = lastOutput.pending_liquid;
  try {
    const res = await fetch('/api/clarify', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        scene: lastOutput.result.scene, command: lastOutput.result.command,
        object_id: p.object_id, contains_liquid: hasLiquid,
        use_rules: lastOutput.result.rules_enabled, source: lastOutput.result.source,
        model: lastOutput.result.model || '', preprocess: lastOutput.preprocess || null,
        preset_id: currentMode === 'preset' ? document.getElementById('presetSelect').value : null,
        human_clarifications: lastOutput.result.human_clarifications || [],
      }),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) { showBanner('err', '澄清失败：' + (data.error || '未知错误')); return; }
    const label = hasLiquid ? '含液体（已保留防洒约束）' : '空容器（不含液体）';
    renderResult(data, 'ok', `✅ 已人工确认 ${p.object_id} 为${label}，本地重算耗时 ${data.result.elapsed_ms} ms，当前状态：${data.result.status}`);
  } catch (e) {
    showBanner('err', '提交澄清失败：' + e.message);
  }
}

// ---------------- 批量文件夹逻辑 ----------------

async function pickFolderInto(inputId, autoScan) {
  try {
    const cur = document.getElementById(inputId).value.trim();
    const res = await fetch('/api/pick-folder', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({title: autoScan ? '选择待测试图片文件夹' : '选择批量结果导出文件夹', initial_dir: cur}),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) { showBanner('err', data.error || '无法打开文件夹选择器', 'batchBanner'); return; }
    if (data.folder) {
      document.getElementById(inputId).value = data.folder;
      if (autoScan) await scanBatchFolder();
    }
  } catch (e) {
    showBanner('err', '选择文件夹失败：' + e.message, 'batchBanner');
  }
}

async function scanBatchFolder() {
  const folder = document.getElementById('batchFolderInput').value.trim();
  if (!folder) { showBanner('err', '请先选择或输入文件夹路径。', 'batchBanner'); return; }
  showBanner('info', '正在扫描文件夹中的图片...', 'batchBanner');
  try {
    const res = await fetch('/api/batch/scan', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({folder}),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) { showBanner('err', data.error || '扫描失败', 'batchBanner'); return; }
    batchId = data.batch_id;
    batchSkippedClarify = new Set();
    const defCmd = document.getElementById('batchDefaultCmd').value.trim();
    batchItems = data.items.map(it => ({
      ...it, checked: true, command: defCmd, state: 'pending', status: '', pending_liquid: null, error: '',
    }));
    document.getElementById('exportDirInput').value = data.default_export_dir;
    document.getElementById('batchQueueSection').style.display = 'flex';
    document.getElementById('batchExportBox').style.display = 'none';
    document.getElementById('batchClarifyCard').classList.remove('show');
    renderBatchList();
    showBanner('ok', `已按顺序扫描到 ${data.count} 张图片，请逐条核对或修改指令后点击「开始顺序批量分析」。`, 'batchBanner');
  } catch (e) {
    showBanner('err', '扫描失败：' + e.message, 'batchBanner');
  }
}

function fillAllBatchCmds() {
  const cmd = document.getElementById('batchDefaultCmd').value.trim();
  batchItems.forEach(it => { it.command = cmd; });
  renderBatchList();
}

function badgeForItem(it) {
  if (it.state === 'running') return '<span class="pill">分析中...</span>';
  if (it.state === 'error') return '<span class="pill err">❌ 失败</span>';
  if (it.state === 'pending') return '<span class="pill">待处理</span>';
  if (it.pending_liquid) return '<span class="pill warn">⚠️ 待澄清</span>';
  if (it.status === 'ready_for_review') return '<span class="pill ok">✅ 待审核</span>';
  if (it.status === 'blocked') return '<span class="pill err">🛑 被阻止</span>';
  return '<span class="pill warn">待确认</span>';
}

function renderBatchList() {
  const box = document.getElementById('batchList');
  box.innerHTML = batchItems.map((it, idx) => `
    <div class="bitem ${batchClarifyItemId === it.id ? 'active' : ''}" id="bitem_${it.id}">
      <div class="bhead" onclick="previewBatchItem('${it.id}')">
        <input type="checkbox" ${it.checked ? 'checked' : ''} onclick="event.stopPropagation(); batchItems[${idx}].checked = this.checked">
        <img class="bthumb" src="${it.thumb_url}" alt="">
        <div class="bmeta">
          <div class="bname">${it.id} · ${it.filename}</div>
          <div class="bsub">${fmtBytes(it.size_bytes)}${it.error ? ' · ' + it.error : ''}</div>
        </div>
        ${badgeForItem(it)}
      </div>
      <input type="text" value="${(it.command || '').replace(/"/g, '&quot;')}"
        placeholder="输入该图片的中文操作指令"
        ${batchRunning ? 'disabled' : ''}
        oninput="batchItems[${idx}].command = this.value">
    </div>
  `).join('');
}

async function previewBatchItem(itemId) {
  const it = batchItems.find(x => x.id === itemId);
  if (!it || it.state !== 'done') return;
  try {
    const res = await fetch(`/api/batch/item?batch_id=${encodeURIComponent(batchId)}&item_id=${encodeURIComponent(itemId)}`);
    const data = await res.json();
    if (res.ok && data.ok) {
      showPreviewHtml(data.html, `[${it.id}] ${it.filename} · ${data.result.command}（${data.result.status}）`, data);
      if (it.pending_liquid) {
        batchClarifyItemId = itemId;
        showBatchClarifyCard();
        renderBatchList();
      }
    }
  } catch (e) {}
}

function stopBatchQueue() { batchStopRequested = true; }

async function runBatchQueue() {
  if (!batchId || !batchItems.length) return;
  const targets = batchItems.filter(it => it.checked);
  if (!targets.length) { showBanner('err', '请至少勾选一张待分析图片。', 'batchBanner'); return; }
  const missing = targets.find(it => !it.command || !it.command.trim());
  if (missing) { showBanner('err', `图片 ${missing.id} (${missing.filename}) 尚未填写指令，请补充后再开始。`, 'batchBanner'); return; }

  batchRunning = true;
  batchStopRequested = false;
  batchSkippedClarify = new Set();
  document.getElementById('batchRunBtn').disabled = true;
  document.getElementById('batchStopBtn').style.display = 'inline-block';
  document.getElementById('batchProgWrap').classList.add('show');
  document.getElementById('batchClarifyCard').classList.remove('show');
  const cfg = getCommonCfg();

  let doneCount = 0;
  for (let i = 0; i < targets.length; i++) {
    if (batchStopRequested) break;
    const it = targets[i];
    it.state = 'running';
    it.error = '';
    renderBatchList();
    document.getElementById('batchProgBar').style.width = `${Math.round((i / targets.length) * 100)}%`;
    showBanner('info', `正在顺序分析 (${i + 1}/${targets.length})：${it.id} · ${it.filename} ...`, 'batchBanner');

    try {
      const res = await fetch('/api/batch/analyze-item', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(Object.assign({batch_id: batchId, item_id: it.id, command: it.command.trim()}, cfg)),
      });
      const data = await res.json();
      if (!res.ok || !data.ok) {
        it.state = 'error';
        it.error = data.error || '分析失败';
      } else {
        it.state = 'done';
        it.status = data.result.status;
        it.pending_liquid = data.pending_liquid;
        doneCount++;
        showPreviewHtml(data.html, `[${it.id}] ${it.filename} · ${data.result.command}（${data.result.status}）`, data);
      }
    } catch (e) {
      it.state = 'error';
      it.error = e.message;
    }
    renderBatchList();
  }

  document.getElementById('batchProgBar').style.width = '100%';
  batchRunning = false;
  document.getElementById('batchRunBtn').disabled = false;
  document.getElementById('batchStopBtn').style.display = 'none';
  renderBatchList();

  if (doneCount > 0) document.getElementById('batchExportBox').style.display = 'flex';
  advanceBatchClarification(true);
}

function getPendingClarifyItems() {
  return batchItems.filter(it => it.state === 'done' && it.pending_liquid && !batchSkippedClarify.has(it.id));
}

function advanceBatchClarification(fromRunEnd = false) {
  const pending = getPendingClarifyItems();
  if (pending.length > 0) {
    batchClarifyItemId = pending[0].id;
    showBatchClarifyCard();
    previewBatchItem(batchClarifyItemId);
    renderBatchList();
    showBanner('info', `批量推理完成，共有 ${pending.length} 张图片需要逐个确认容器液体状态（也可直接跳过并导出）。`, 'batchBanner');
  } else {
    batchClarifyItemId = '';
    document.getElementById('batchClarifyCard').classList.remove('show');
    renderBatchList();
    if (fromRunEnd) {
      showBanner('ok', '✅ 批量顺序分析全部完成，且无待澄清项！请在下方勾选需要导出的内容并保存到指定文件夹。', 'batchBanner');
    } else {
      showBanner('ok', '✅ 所有待澄清项已处理完毕！现在可以在下方勾选内容并批量保存到指定文件夹。', 'batchBanner');
    }
  }
}

function showBatchClarifyCard() {
  const pending = getPendingClarifyItems();
  const it = batchItems.find(x => x.id === batchClarifyItemId);
  if (!it || !it.pending_liquid) { document.getElementById('batchClarifyCard').classList.remove('show'); return; }
  const idx = pending.findIndex(x => x.id === it.id);
  const pos = idx >= 0 ? `${idx + 1} / ${pending.length}` : '1 / 1';
  document.getElementById('batchClarifyTitle').textContent = `💬 逐个澄清（剩余 ${pos}）：${it.id} · ${it.filename}`;
  document.getElementById('batchClarifyDesc').textContent =
    `目标 ${it.pending_liquid.object_id} (${it.pending_liquid.category}) 液体状态未知，右侧已展示该图。请确认（本地 < 1 ms 重算并自动跳下一张）：`;
  document.getElementById('batchClarifyCard').classList.add('show');
}

async function submitBatchClarify(hasLiquid) {
  const it = batchItems.find(x => x.id === batchClarifyItemId);
  if (!it) return;
  try {
    const res = await fetch('/api/batch/clarify-item', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({batch_id: batchId, item_id: it.id, contains_liquid: hasLiquid}),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) { showBanner('err', '澄清失败：' + (data.error || '未知错误'), 'batchBanner'); return; }
    it.status = data.result.status;
    it.pending_liquid = data.pending_liquid;
    showPreviewHtml(data.html, `[${it.id}] ${it.filename} · ${data.result.command}（${data.result.status}）`, data);
    advanceBatchClarification(false);
  } catch (e) {
    showBanner('err', '提交澄清失败：' + e.message, 'batchBanner');
  }
}

function skipBatchClarify() {
  if (batchClarifyItemId) batchSkippedClarify.add(batchClarifyItemId);
  advanceBatchClarification(false);
}

async function exportBatch() {
  const outDir = document.getElementById('exportDirInput').value.trim();
  const formats = [];
  if (document.getElementById('expHtml').checked) formats.push('html');
  if (document.getElementById('expJson').checked) formats.push('json');
  if (document.getElementById('expMd').checked) formats.push('md');
  if (document.getElementById('expCsv').checked) formats.push('summary_csv');
  if (document.getElementById('expSumMd').checked) formats.push('summary_md');
  const filterVal = document.getElementById('expStatusFilter').value;
  const only_statuses = filterVal ? [filterVal] : [];

  try {
    const res = await fetch('/api/batch/export', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({batch_id: batchId, output_dir: outDir, formats, only_statuses}),
    });
    const data = await res.json();
    if (!res.ok || !data.ok) { showBanner('err', '导出失败：' + (data.error || '未知错误'), 'batchBanner'); return; }
    lastExportDir = data.output_dir;
    document.getElementById('openExportBtn').style.display = 'inline-block';
    showBanner('ok', `✅ 已成功导出 ${data.item_count} 条结果，共写入 ${data.file_count} 个文件至：${data.output_dir}`, 'batchBanner');
  } catch (e) {
    showBanner('err', '导出请求失败：' + e.message, 'batchBanner');
  }
}

async function openExportFolder() {
  if (!lastExportDir) return;
  try {
    await fetch('/api/open-folder', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({folder: lastExportDir}),
    });
  } catch (e) {}
}

function downloadFile(kind) {
  if (!lastOutput) return;
  let content, mime, ext;
  if (kind === 'html') { content = lastOutput.html; mime = 'text/html;charset=utf-8'; ext = 'html'; }
  else if (kind === 'json') { content = JSON.stringify(lastOutput.result, null, 2); mime = 'application/json;charset=utf-8'; ext = 'json'; }
  else { content = lastOutput.markdown || ''; mime = 'text/markdown;charset=utf-8'; ext = 'md'; }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([content], {type: mime}));
  a.download = `desk_safety_result.${ext}`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

function openInNewTab() {
  if (!lastOutput) return;
  const w = window.open('', '_blank');
  if (w) { w.document.open(); w.document.write(lastOutput.html); w.document.close(); }
}

async function shutdownApp() {
  if (!confirm('确定要退出本地安全助手服务吗？')) return;
  try { await fetch('/api/shutdown', {method: 'POST'}); } catch (e) {}
  document.body.innerHTML = '<div style="padding:60px;text-align:center;font-family:Microsoft YaHei,sans-serif"><h2>服务已安全关闭</h2><p>您可以关闭此浏览器标签页。</p></div>';
}

refreshStatus();
</script>
</body>
</html>
"""


class AppHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return  # 保持控制台整洁

    def _send_json(self, obj: dict, status: int = HTTPStatus.OK):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise InputError("非法 Content-Length") from exc
        if length <= 0 or length > MAX_POST_BYTES:
            raise InputError("请求体积超出限制（最大支持约 25 MB 原图）。")
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeError) as exc:
            raise InputError("请求 JSON 格式不正确。") from exc

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            body = UI_HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/status":
            scenes = read_json(ROOT / "data" / "scenes.json")
            presets = [{"id": s["id"], "title": s["title"], "commands": s["commands"]} for s in scenes]
            self._send_json({
                "ok": True,
                "presets": presets,
                "ollama": probe_ollama(),
                "pillow": HAS_PILLOW,
                "app_dir": str(APP_DIR),
            })
            return
        if path == "/api/batch/thumb":
            try:
                bid = (qs.get("batch_id") or [""])[0]
                iid = (qs.get("item_id") or [""])[0]
                _, item = _get_batch_item(bid, iid)
                data, mime = make_thumbnail_bytes(item["path"])
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except Exception:
                self._send_json({"ok": False, "error": "无法读取缩略图"}, HTTPStatus.NOT_FOUND)
            return
        if path == "/api/batch/item":
            try:
                bid = (qs.get("batch_id") or [""])[0]
                iid = (qs.get("item_id") or [""])[0]
                _, item = _get_batch_item(bid, iid)
                if not item.get("result"):
                    raise InputError("该项尚未分析完成。")
                self._send_json({
                    "ok": True,
                    "item_id": iid,
                    "filename": item["filename"],
                    "result": item["result"],
                    "markdown": item["markdown"],
                    "html": item["html"],
                    "pending_liquid": item["pending_liquid"],
                })
            except InputError as exc:
                self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return
        self._send_json({"ok": False, "error": "Not Found"}, HTTPStatus.NOT_FOUND)

    def do_POST(self):
        if self.path == "/api/shutdown":
            self._send_json({"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        routes = {
            "/api/analyze": handle_analyze,
            "/api/clarify": handle_clarify,
            "/api/batch/scan": handle_batch_scan,
            "/api/batch/analyze-item": handle_batch_analyze_item,
            "/api/batch/clarify-item": handle_batch_clarify_item,
            "/api/batch/export": handle_batch_export,
            "/api/pick-folder": lambda p: {"ok": True, "folder": _pick_folder_dialog(p.get("title") or "选择文件夹", p.get("initial_dir") or "")},
            "/api/open-folder": lambda p: (_open_folder_in_explorer(p.get("folder") or ""), {"ok": True})[1],
        }
        handler = routes.get(self.path)
        if handler is None:
            self._send_json({"ok": False, "error": "Not Found"}, HTTPStatus.NOT_FOUND)
            return
        try:
            payload = self._read_json_body()
            out = handler(payload)
            self._send_json(out, HTTPStatus.OK)
        except (InputError, ProviderError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_json({"ok": False, "error": f"内部错误：{exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)


def create_server(host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), AppHandler)


def main(argv=None):
    parser = argparse.ArgumentParser(description="桌面机器人安全约束生成 — 本地可视化工作台")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=0, help="端口（默认 0 自动分配空闲端口）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    args = parser.parse_args(argv)

    server = create_server(args.host, args.port)
    actual_port = server.server_address[1]
    url = f"http://{args.host}:{actual_port}/"
    print(f"桌面机器人安全约束助手已启动：{url}", flush=True)
    print("提示：在浏览器页面右上角点击「退出服务」或按 Ctrl+C 可关闭。", flush=True)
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
