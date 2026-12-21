"""命令行入口：场景或图片与指令转为 JSON 和任务报告。"""
import argparse
import base64
import json
import os
import sys
import time
from pathlib import Path

from safety.core import (
    ROOT,
    STATUS_BLOCKED,
    STATUS_CLARIFY,
    STATUS_READY,
    InputError,
    analyze,
    apply_liquid_clarification,
    get_pending_liquid_target,
)
from safety.preprocess import preprocess_image
from safety.provider import MAX_IMAGE_BYTES, ProviderError, recognize
from safety.visualize import write_html


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InputError(f"无法读取 JSON 文件 {path}，请检查路径和 UTF-8 编码。") from exc


def image_bytes(path):
    """读取并校验 PNG/JPEG，返回原始字节；格式、大小或文件头不符时抛 InputError。"""
    suffix = path.suffix.lower()
    if suffix not in (".png", ".jpg", ".jpeg"):
        raise InputError("图片须为 PNG/JPEG 文件。")
    if path.stat().st_size > MAX_IMAGE_BYTES:
        raise InputError("图片不能超过 6 MB。")
    data = path.read_bytes()
    is_png = data.startswith(b"\x89PNG\r\n\x1a\n")
    is_jpeg = data.startswith(b"\xff\xd8\xff")
    if suffix == ".png" and not is_png:
        raise InputError("图片内容与 PNG 扩展名不符。")
    if suffix != ".png" and not is_jpeg:
        raise InputError("图片内容与 JPEG 扩展名不符。")
    return data


def image_data_url(path, *, return_meta: bool = False):
    """读取图片并在超限/大图/非标准格式时自动预处理，返回 data URL（可选同时返回原始字节与预处理信息）。"""
    raw = path.read_bytes()
    data, mime, info = preprocess_image(raw, filename=path.name)
    url = f"data:{mime};base64," + base64.b64encode(data).decode("ascii")
    return (url, data, info) if return_meta else url


def resolve_scene_image(args, processed_image_bytes=None):
    """为 HTML 可视化选择背景图：在线图片 > --scene-image > 预置场景示意图。"""
    if processed_image_bytes is not None:
        return processed_image_bytes
    if args.image:
        return image_bytes(args.image)
    if args.scene_image:
        return image_bytes(args.scene_image)
    if args.preset:
        preset_image = ROOT / "data" / "images" / f"{args.preset}.png"
        if preset_image.exists():
            return image_bytes(preset_image)
    return None


def task_report(result):
    status = {STATUS_READY: "待审核", STATUS_CLARIFY: "需要澄清", STATUS_BLOCKED: "被规则阻止"}
    task = result["task"]
    lines = ["# 桌面操作任务规范", "", f"指令：{result['command']}",
             f"状态：{status[result['status']]}", f"来源：{result['source']}",
             f"耗时：{result.get('elapsed_ms', '—')} ms", "",
             f"动作：{task['action']}；目标：{task['target_id']}；目的地：{task['destination_id']}；方向：{task['direction']}",
             "", "## 需要处理的信息", ""]
    issues = result["blocked_reasons"] + result["clarifications"]
    lines.extend("- " + s for s in issues)
    if not issues:
        lines.append("任务字段完整，仍需规划、定位与人工审核。")
    if result.get("human_clarifications"):
        lines += ["", "## 人工澄清记录", ""]
        lines.extend("- " + s for s in result["human_clarifications"])
    lines += ["", "## 建议步骤", ""]
    lines.extend(f"{s['index']}. {s['description']}" for s in result["task_plan"])
    if not result["task_plan"]:
        lines.append("尚未生成步骤，先解决澄清或禁止项。")
    lines += ["", "## 安全约束", ""]
    for c in result["constraints"]:
        lines.extend([f"- {c['rule_id']}：{c['description']}（{c['subject_id']} → {c['object_id'] or '任务'}）",
                      f"  - 依据：{c['evidence']}",
                      f"  - 参数：{json.dumps(c['parameters'], ensure_ascii=False)}",
                      f"  - 来源：{c['parameter_source']}"])
    if not result["rules_enabled"]:
        lines.append("规则已关闭，仅用于消融对照。")
    lines += ["", "## 使用限制", ""] + ["- " + s for s in result["limitations"]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="桌面机器人任务解析与安全约束生成（命令行）")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--preset", help="预置场景 ID，例如 desk")
    inputs.add_argument("--scene", type=Path, help="UTF-8 场景 JSON 文件")
    parser.add_argument("--scene-image", type=Path, help="与 --scene 配套的图片，仅用于 HTML 叠加")
    inputs.add_argument("--image", type=Path, help="调用视觉模型分析 PNG/JPEG 图片")
    parser.add_argument("--command", help="一条中文操作指令")
    parser.add_argument("--list-scenes", action="store_true", help="列出预置场景后退出")
    parser.add_argument("--no-rules", action="store_true", help="关闭规则，仅用于对照")
    parser.add_argument("--output", type=Path, help="完整 JSON 输出路径")
    parser.add_argument("--report", type=Path, help="Markdown 任务报告输出路径")
    parser.add_argument("--html", type=Path, help="自包含 HTML 可视化输出路径")
    parser.add_argument("--interactive", "-i", action="store_true", help="液体状态未知时在终端交互式人工澄清")
    parser.add_argument("--confirm-liquid", choices=("yes", "no"), help="非交互式确认目标容器是否含液体（yes/no）")
    args = parser.parse_args(argv)
    try:
        scenes = read_json(ROOT / "data/scenes.json")
        if args.list_scenes:
            if args.preset or args.scene or args.image or args.command or args.output or args.report or args.html or args.no_rules:
                raise InputError("--list-scenes 请单独使用。")
            print(json.dumps([{"id": s["id"], "title": s["title"], "commands": s["commands"]} for s in scenes], ensure_ascii=False, indent=2))
            return 0
        if not (args.preset or args.scene or args.image):
            raise InputError("请指定 --preset、--scene 或 --image；可用 --list-scenes 查看示例。")
        if args.scene_image is not None and not args.scene:
            raise InputError("--scene-image 只能与 --scene 一起使用。")
        if not isinstance(args.command, str) or not args.command.strip() or len(args.command) > 500:
            raise InputError("请用 --command 提供 1—500 字的单步操作指令。")
        destinations = [p.resolve() for p in (args.output, args.report, args.html) if p is not None]
        if len(destinations) != len(set(destinations)):
            raise InputError("JSON 输出、报告与 HTML 路径不能相同。")
        if any(p == source.resolve() for p in destinations for source in (args.scene, args.image, args.scene_image) if source):
            raise InputError("输出不能覆盖输入场景或图片。")
        started = time.perf_counter()
        task_spec = None
        processed_img_bytes = None
        preprocess_info = None
        if args.image:
            data_url, processed_img_bytes, preprocess_info = image_data_url(args.image, return_meta=True)
            scene, task_spec = recognize(data_url, args.command)
            source = "vlm_inference"
        elif args.scene:
            scene, source = read_json(args.scene), "manual_annotation"
        else:
            selected = next((s for s in scenes if s["id"] == args.preset), None)
            if selected is None:
                raise InputError("预置场景不存在，请用 --list-scenes 查询。")
            scene, source = selected["scene"], "preset_annotation"
        result = analyze(scene, args.command, task_spec, not args.no_rules, source)
        pending = get_pending_liquid_target(result)
        if pending and (args.confirm_liquid or args.interactive):
            confirmed = None
            if args.confirm_liquid:
                confirmed = args.confirm_liquid == "yes"
            elif args.interactive:
                print(
                    f"[人工澄清] 目标 {pending['object_id']} ({pending['category']}) 液体状态未知（依据：{pending['evidence']}）。\n"
                    "请确认是否含液体？输入 y=含液体 / n=空容器 / 直接回车跳过：",
                    file=sys.stderr,
                    end="",
                    flush=True,
                )
                ans = sys.stdin.readline().strip().lower()
                if ans in ("y", "yes", "是", "1"):
                    confirmed = True
                elif ans in ("n", "no", "否", "0"):
                    confirmed = False
            if confirmed is not None:
                clarified_scene, note = apply_liquid_clarification(result["scene"], pending["object_id"], confirmed)
                result = analyze(clarified_scene, args.command, task_spec, not args.no_rules, source)
                result["human_clarifications"] = [note]
        if args.image and os.environ.get("VLM_MODEL"):
            result["model"] = os.environ.get("VLM_MODEL")
        if preprocess_info and preprocess_info.get("applied"):
            result["image_preprocess"] = preprocess_info
        result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 2)
        serialized = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        for path, content in ((args.output, serialized), (args.report, task_report(result))):
            if path is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
        if args.html is not None:
            write_html(result, args.html, resolve_scene_image(args, processed_img_bytes))
        print(serialized, end="")
        return 0
    except (InputError, ProviderError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
