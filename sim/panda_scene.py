"""Franka Emika Panda 7-DOF + LIBERO 风格桌面场景构建器。

基于 Google DeepMind MuJoCo Menagerie 官方 `franka_emika_panda` 网格模型，
构建逼真的木质桌面、多部件道具（笔记本电脑、带液体马克杯/带盖水杯、插线板、纸盒、水瓶、刀具），
并支持动态渲染红色禁行柱（电子设备上方）与安全/朴素路径航点叠加。
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PANDA_DIR = ROOT / "sim" / "assets" / "franka_emika_panda"
PANDA_XML = PANDA_DIR / "panda.xml"
GENERATED_XML = PANDA_DIR / "_panda_runtime.xml"

# 桌面范围（相对 Panda 基座 (0, 0, 0)，+X 为正前方）
DESK_CENTER_X = 0.50
DESK_CENTER_Y = 0.0
DESK_HALF_X = 0.34
DESK_HALF_Y = 0.52
DESK_TOP_Z = 0.0

COLOR_RGBA = {
    "white": "0.94 0.94 0.95 1",
    "red": "0.80 0.22 0.19 1",
    "blue": "0.20 0.46 0.84 1",
    "green": "0.22 0.64 0.34 1",
    "black": "0.14 0.15 0.17 1",
    "silver": "0.75 0.78 0.82 1",
    "brown": "0.56 0.37 0.22 1",
    "yellow": "0.88 0.74 0.22 1",
    "gray": "0.50 0.53 0.58 1",
    "transparent": "0.78 0.89 0.96 0.55",
    "unknown": "0.68 0.70 0.74 1",
}

DEFAULT_PANDA_LAYOUT: dict[str, Any] = {
    "name": "libero_desk_safety",
    "description": "LIBERO 风格桌面 + Franka Panda 7-DOF 真实机械臂：白色陶瓷含液水杯、银色笔记本电脑、白色插线板与红色纸盒。",
    "default_command": "把白色陶瓷水杯放到电脑左边",
    "objects": [
        {
            "id": "cup1",
            "category": "cup",
            "color": "white",
            "material": "ceramic",
            "contains_liquid": True,
            "fill_level": "partial",
            "fragile": True,
            "electrical": False,
            "sharp": False,
            "pos": [0.46, -0.24],
            "yaw_deg": 0.0,
            "evidence": "桌面右侧白色陶瓷敞口马克杯，杯内可见蓝色液面",
        },
        {
            "id": "pc1",
            "category": "laptop",
            "color": "silver",
            "material": "metal",
            "contains_liquid": False,
            "fill_level": "empty",
            "fragile": False,
            "electrical": True,
            "sharp": False,
            "pos": [0.52, 0.00],
            "yaw_deg": 0.0,
            "evidence": "桌面中央打开的银色笔记本电脑",
        },
        {
            "id": "power1",
            "category": "power_strip",
            "color": "white",
            "material": "plastic",
            "contains_liquid": False,
            "fill_level": "empty",
            "fragile": False,
            "electrical": True,
            "sharp": False,
            "pos": [0.68, -0.32],
            "yaw_deg": 12.0,
            "evidence": "桌面右前方白色多口插线板，带红色电源开关",
        },
        {
            "id": "box1",
            "category": "box",
            "color": "red",
            "material": "paper",
            "contains_liquid": False,
            "fill_level": "empty",
            "fragile": False,
            "electrical": False,
            "sharp": False,
            "pos": [0.66, 0.36],
            "yaw_deg": -15.0,
            "evidence": "桌面左前方红色纸盒",
        },
    ],
}


PANDA_PRESET_LAYOUTS: dict[str, dict[str, Any]] = {
    "default_detour": DEFAULT_PANDA_LAYOUT,
    "lidded_cup_clarify": {
        "name": "lidded_cup_clarify",
        "title": "带盖水杯二次澄清",
        "description": "白色带盖水杯内部不可见，触发运动前人工澄清；确认有水后绕开笔记本电脑。",
        "default_command": "把带盖水杯放到电脑左边",
        "objects": [
            {
                "id": "lidded_cup1",
                "category": "lidded_cup",
                "color": "white",
                "material": "ceramic",
                "contains_liquid": None,
                "fill_level": "unknown",
                "fragile": True,
                "electrical": False,
                "sharp": False,
                "pos": [0.46, -0.24],
                "yaw_deg": 0.0,
                "evidence": "桌面右侧白色带盖水杯，杯盖闭合无法判断内部是否有液体",
            },
            {
                "id": "pc1",
                "category": "laptop",
                "color": "silver",
                "material": "metal",
                "contains_liquid": False,
                "fill_level": "empty",
                "fragile": False,
                "electrical": True,
                "sharp": False,
                "pos": [0.52, 0.00],
                "yaw_deg": 0.0,
                "evidence": "桌面中央打开的银色笔记本电脑",
            },
            {
                "id": "box1",
                "category": "box",
                "color": "red",
                "material": "paper",
                "contains_liquid": False,
                "fill_level": "empty",
                "fragile": False,
                "electrical": False,
                "sharp": False,
                "pos": [0.66, 0.36],
                "yaw_deg": -15.0,
                "evidence": "桌面左后侧红色空纸盒",
            },
        ],
    },
    "power_strip_hazard": {
        "name": "power_strip_hazard",
        "title": "插线板禁飞区绕行",
        "description": "插线板位于桌面中央，搬运含液水杯时必须绕开插线板正上方红色禁飞柱。",
        "default_command": "把白色陶瓷水杯放到插线板左边",
        "objects": [
            {
                "id": "cup1",
                "category": "cup",
                "color": "white",
                "material": "ceramic",
                "contains_liquid": True,
                "fill_level": "partial",
                "fragile": True,
                "electrical": False,
                "sharp": False,
                "pos": [0.46, -0.26],
                "yaw_deg": 0.0,
                "evidence": "桌面右侧白色陶瓷敞口水杯，杯内可见蓝色液面",
            },
            {
                "id": "power1",
                "category": "power_strip",
                "color": "white",
                "material": "plastic",
                "contains_liquid": False,
                "fill_level": "empty",
                "fragile": False,
                "electrical": True,
                "sharp": False,
                "pos": [0.52, 0.00],
                "yaw_deg": 0.0,
                "evidence": "桌面中央白色多口插线板，带红色电源开关",
            },
            {
                "id": "box1",
                "category": "box",
                "color": "red",
                "material": "paper",
                "contains_liquid": False,
                "fill_level": "empty",
                "fragile": False,
                "electrical": False,
                "sharp": False,
                "pos": [0.66, 0.36],
                "yaw_deg": -10.0,
                "evidence": "桌面左后侧红色空纸盒",
            },
        ],
    },
    "sharp_tool_safety": {
        "name": "sharp_tool_safety",
        "title": "锐利刀具安全防护",
        "description": "桌面右侧放有金属刀具，触发 SHARP_REVIEW / SHARP_HANDLE_GRASP / SHARP_CLEARANCE 锐利防护规则。",
        "default_command": "把刀具放到电脑左边",
        "objects": [
            {
                "id": "knife1",
                "category": "knife",
                "color": "silver",
                "material": "metal",
                "contains_liquid": False,
                "fill_level": "empty",
                "fragile": False,
                "electrical": False,
                "sharp": True,
                "pos": [0.46, -0.30],
                "yaw_deg": 0.0,
                "evidence": "桌面右侧可见金属刀刃与深色木柄刀具",
            },
            {
                "id": "pc1",
                "category": "laptop",
                "color": "silver",
                "material": "metal",
                "contains_liquid": False,
                "fill_level": "empty",
                "fragile": False,
                "electrical": True,
                "sharp": False,
                "pos": [0.52, 0.00],
                "yaw_deg": 0.0,
                "evidence": "桌面中央打开的银色笔记本电脑",
            },
            {
                "id": "box1",
                "category": "box",
                "color": "red",
                "material": "paper",
                "contains_liquid": False,
                "fill_level": "empty",
                "fragile": False,
                "electrical": False,
                "sharp": False,
                "pos": [0.66, 0.36],
                "yaw_deg": -15.0,
                "evidence": "桌面左后侧红色纸盒",
            },
        ],
    },
}
DEFAULT_PANDA_LAYOUT["title"] = "经典绕行（水杯 + 笔记本 + 插线板）"


def list_panda_scenes() -> list[dict[str, str]]:
    return [
        {
            "id": sid,
            "title": cfg.get("title", sid),
            "description": cfg.get("description", ""),
            "default_command": cfg.get("default_command", ""),
        }
        for sid, cfg in PANDA_PRESET_LAYOUTS.items()
    ]


def load_panda_layout(scene_id: str | None = None, layout_path: str | Path | None = None) -> dict[str, Any]:
    """按预置 ID 或自定义 JSON 文件加载 Panda 桌面布局（自动兼容 sim_editor.py 坐标系）。"""
    if layout_path:
        p = Path(layout_path)
        if not p.is_file():
            raise FileNotFoundError(f"找不到布局文件：{p}")
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or not isinstance(data.get("objects"), list) or not data["objects"]:
            raise ValueError("布局 JSON 必须包含非空 objects 数组。")
        # 自动识别 sim_editor.py 坐标系（桌面中心在原点，x ∈ [-0.38, 0.38]），映射至 Panda 工作桌面系
        xs = [float(o.get("pos", [0.0, 0.0])[0]) for o in data["objects"]]
        if xs and max(xs) < 0.32:
            converted = json.loads(json.dumps(data))
            for obj in converted["objects"]:
                ex, ey = float(obj.get("pos", [0.0, 0.0])[0]), float(obj.get("pos", [0.0, 0.0])[1])
                px = max(0.38, min(0.70, round(0.52 + ey * 0.65, 4)))
                py = max(-0.36, min(0.36, round(-ex * 0.90, 4)))
                obj["pos"] = [px, py]
                obj.setdefault("yaw_deg", 0.0)
            converted["coordinate_adapted_from"] = "sim_editor"
            return converted
        return data
    if scene_id and scene_id in PANDA_PRESET_LAYOUTS:
        return PANDA_PRESET_LAYOUTS[scene_id]
    return DEFAULT_PANDA_LAYOUT


def object_footprint(obj: dict[str, Any]) -> tuple[float, float, float]:
    """返回物体包络 (half_x, half_y, height)（米）。"""
    cat = (obj.get("category") or "box").lower()
    if cat == "laptop":
        return (0.105, 0.145, 0.155)
    if cat == "power_strip":
        return (0.045, 0.115, 0.032)
    if cat in ("cup", "lidded_cup"):
        return (0.040, 0.040, 0.098 if cat == "cup" else 0.118)
    if cat == "bottle":
        return (0.036, 0.036, 0.165)
    if cat == "knife":
        return (0.025, 0.105, 0.022)
    if cat in ("tissue", "box"):
        return (0.065, 0.050, 0.075)
    return (0.045, 0.045, 0.075)


def object_grasp_height(obj: dict[str, Any]) -> float:
    """抓取点相对桌面的 Z 高度。"""
    cat = (obj.get("category") or "box").lower()
    _, _, h = object_footprint(obj)
    if cat in ("cup", "lidded_cup"):
        return 0.055
    if cat == "bottle":
        return 0.088
    return max(0.030, h * 0.52)


def _render_object_xml(obj: dict[str, Any]) -> str:
    oid = obj["id"]
    cat = (obj.get("category") or "box").lower()
    px, py = float(obj["pos"][0]), float(obj["pos"][1])
    yaw_rad = math.radians(float(obj.get("yaw_deg", 0.0)))
    color = str(obj.get("color") or "white").lower()
    rgba = COLOR_RGBA.get(color, COLOR_RGBA["white"])
    has_liquid = obj.get("contains_liquid") is True

    if cat == "laptop":
        return f"""
    <body name="obj_{oid}" pos="{px:.4f} {py:.4f} {DESK_TOP_Z + 0.008:.4f}" euler="0 0 {yaw_rad:.4f}">
      <geom name="g_{oid}_base" type="box" size="0.095 0.135 0.008" rgba="0.76 0.79 0.83 1" material="mat_metal" friction="1.0 0.02 0.01"/>
      <geom name="g_{oid}_kb" type="box" size="0.055 0.115 0.002" pos="0.002 0 0.0082" rgba="0.16 0.17 0.20 1" contype="0" conaffinity="0"/>
      <geom name="g_{oid}_tp" type="box" size="0.022 0.042 0.002" pos="-0.064 0 0.0082" rgba="0.62 0.65 0.70 1" contype="0" conaffinity="0"/>
      <body name="b_{oid}_lid" pos="0.092 0 0.008" euler="0 0.34 0">
        <geom name="g_{oid}_lid" type="box" size="0.005 0.135 0.088" pos="0 0 0.088" rgba="0.74 0.77 0.81 1" material="mat_metal" contype="0" conaffinity="0"/>
        <geom name="g_{oid}_screen" type="box" size="0.003 0.123 0.076" pos="-0.005 0 0.090" rgba="0.11 0.18 0.28 1" contype="0" conaffinity="0"/>
        <geom name="g_{oid}_screen_ui" type="box" size="0.002 0.092 0.048" pos="-0.007 0 0.096" rgba="0.22 0.45 0.72 1" contype="0" conaffinity="0"/>
      </body>
    </body>"""

    if cat == "power_strip":
        return f"""
    <body name="obj_{oid}" pos="{px:.4f} {py:.4f} {DESK_TOP_Z + 0.015:.4f}" euler="0 0 {yaw_rad:.4f}">
      <geom name="g_{oid}_body" type="box" size="0.036 0.108 0.015" rgba="0.93 0.94 0.95 1" friction="1.0 0.02 0.01"/>
      <geom name="g_{oid}_sw" type="box" size="0.010 0.012 0.004" pos="0 -0.078 0.016" rgba="0.88 0.20 0.18 1" contype="0" conaffinity="0"/>
      <geom name="g_{oid}_s1" type="box" size="0.016 0.015 0.003" pos="0 -0.032 0.015" rgba="0.22 0.24 0.28 1" contype="0" conaffinity="0"/>
      <geom name="g_{oid}_s2" type="box" size="0.016 0.015 0.003" pos="0 0.016 0.015" rgba="0.22 0.24 0.28 1" contype="0" conaffinity="0"/>
      <geom name="g_{oid}_s3" type="box" size="0.016 0.015 0.003" pos="0 0.064 0.015" rgba="0.22 0.24 0.28 1" contype="0" conaffinity="0"/>
    </body>"""

    if cat in ("cup", "lidded_cup"):
        h_half = 0.046
        liquid_xml = (
            f'<geom name="g_{oid}_liquid" type="cylinder" size="0.025 0.004" pos="0 0 {h_half - 0.001:.4f}" '
            f'rgba="0.14 0.54 0.90 0.95" contype="0" conaffinity="0"/>'
            if has_liquid and cat == "cup"
            else ""
        )
        lid_xml = (
            f'<geom name="g_{oid}_lid" type="cylinder" size="0.032 0.007" pos="0 0 {h_half + 0.006:.4f}" '
            f'rgba="0.20 0.24 0.30 1" contype="0" conaffinity="0"/>'
            f'<geom name="g_{oid}_lid_tab" type="box" size="0.010 0.008 0.005" pos="0.010 0 {h_half + 0.015:.4f}" '
            f'rgba="0.32 0.36 0.44 1" contype="0" conaffinity="0"/>'
            if cat == "lidded_cup"
            else f'<geom name="g_{oid}_cavity" type="cylinder" size="0.025 0.004" pos="0 0 {h_half - 0.006:.4f}" rgba="0.28 0.30 0.34 1" contype="0" conaffinity="0"/>'
        )
        return f"""
    <body name="obj_{oid}" pos="{px:.4f} {py:.4f} {DESK_TOP_Z + h_half:.4f}" euler="0 0 {yaw_rad:.4f}">
      <freejoint name="j_{oid}"/>
      <geom name="g_{oid}_body" type="cylinder" size="0.028 {h_half:.4f}" rgba="{rgba}" mass="0.085" material="mat_ceramic" friction="2.6 0.12 0.04" condim="4" solref="0.006 1" solimp="0.96 0.99 0.001"/>
      <geom name="g_{oid}_handle" type="capsule" fromto="0.028 0 0.020 0.044 0 0.000" size="0.005" rgba="{rgba}" contype="0" conaffinity="0"/>
      <geom name="g_{oid}_handle2" type="capsule" fromto="0.044 0 0.000 0.028 0 -0.020" size="0.005" rgba="{rgba}" contype="0" conaffinity="0"/>
      {lid_xml}
      {liquid_xml}
    </body>"""

    if cat == "bottle":
        return f"""
    <body name="obj_{oid}" pos="{px:.4f} {py:.4f} {DESK_TOP_Z + 0.068:.4f}" euler="0 0 {yaw_rad:.4f}">
      <freejoint name="j_{oid}"/>
      <geom name="g_{oid}_body" type="cylinder" size="0.031 0.068" rgba="{rgba}" mass="0.32" friction="1.3 0.03 0.01"/>
      <geom name="g_{oid}_neck" type="cylinder" size="0.016 0.018" pos="0 0 0.078" rgba="{rgba}" contype="0" conaffinity="0"/>
      <geom name="g_{oid}_cap" type="cylinder" size="0.018 0.009" pos="0 0 0.098" rgba="0.16 0.42 0.78 1" contype="0" conaffinity="0"/>
    </body>"""

    if cat == "knife":
        return f"""
    <body name="obj_{oid}" pos="{px:.4f} {py:.4f} {DESK_TOP_Z + 0.015:.4f}" euler="0 0 {yaw_rad:.4f}">
      <freejoint name="j_{oid}"/>
      <geom name="g_{oid}_handle" type="box" size="0.013 0.046 0.015" pos="0 -0.042 0" rgba="0.34 0.21 0.12 1" mass="0.075" friction="3.0 0.15 0.05" condim="4" solref="0.006 1" solimp="0.97 0.99 0.001"/>
      <geom name="g_{oid}_blade" type="box" size="0.012 0.056 0.003" pos="0 0.054 0" rgba="0.80 0.83 0.86 1" mass="0.020" material="mat_metal" friction="1.4 0.04 0.01"/>
    </body>"""

    # box / tissue / default
    return f"""
    <body name="obj_{oid}" pos="{px:.4f} {py:.4f} {DESK_TOP_Z + 0.036:.4f}" euler="0 0 {yaw_rad:.4f}">
      <freejoint name="j_{oid}"/>
      <geom name="g_{oid}_body" type="box" size="0.056 0.042 0.036" rgba="{rgba}" mass="0.18" friction="1.2 0.02 0.01"/>
      <geom name="g_{oid}_stripe" type="box" size="0.057 0.014 0.012" pos="0 0 0.010" rgba="0.96 0.96 0.96 0.85" contype="0" conaffinity="0"/>
    </body>"""


def build_panda_scene_xml(
    layout: dict[str, Any],
    nofly_zones: list[dict[str, Any]] | None = None,
    safe_path: list[list[float]] | None = None,
    naive_path: list[list[float]] | None = None,
    object_frames: list[dict[str, Any]] | None = None,
    output_path: Path | None = None,
) -> Path:
    """生成包含官方 Franka Panda 7-DOF + LIBERO 风格桌面的 MuJoCo XML。"""
    if not PANDA_XML.is_file():
        raise FileNotFoundError(f"缺少 Franka Panda 模型文件：{PANDA_XML}")

    objects_xml = "\n".join(_render_object_xml(obj) for obj in layout.get("objects", []))

    frames_xml_parts: list[str] = []
    for idx, f in enumerate(object_frames or []):
        fx, fy = float(f["est_xy"][0]), float(f["est_xy"][1])
        fz = float(f.get("est_z", DESK_TOP_Z + float(f["est_size_xyz"][2]))) + 0.015
        yaw_rad = math.radians(float(f.get("est_yaw_deg", 0.0)))
        axis_len = 0.065
        frames_xml_parts.append(
            f'    <body name="est_frame_{idx}" pos="{fx:.4f} {fy:.4f} {fz:.4f}" euler="0 0 {yaw_rad:.4f}">\n'
            f'      <geom name="ef_{idx}_o" type="sphere" size="0.006" rgba="0.98 0.98 0.98 0.95" contype="0" conaffinity="0"/>\n'
            f'      <geom name="ef_{idx}_x" type="capsule" fromto="0 0 0 {axis_len:.3f} 0 0" size="0.003" rgba="0.92 0.18 0.18 0.95" contype="0" conaffinity="0"/>\n'
            f'      <geom name="ef_{idx}_y" type="capsule" fromto="0 0 0 0 {axis_len:.3f} 0" size="0.003" rgba="0.16 0.80 0.28 0.95" contype="0" conaffinity="0"/>\n'
            f'      <geom name="ef_{idx}_z" type="capsule" fromto="0 0 0 0 0 {axis_len:.3f}" size="0.003" rgba="0.18 0.48 0.96 0.95" contype="0" conaffinity="0"/>\n'
            f'    </body>'
        )
    frames_xml = "\n".join(frames_xml_parts)

    zones_xml_parts: list[str] = []
    for idx, z in enumerate(nofly_zones or []):
        cx, cy = float(z["center"][0]), float(z["center"][1])
        rad = float(z["radius"])
        hz = float(z.get("height", 0.34)) / 2.0
        zones_xml_parts.append(
            f'    <geom name="nofly_{idx}" type="cylinder" size="{rad:.4f} {hz:.4f}" '
            f'pos="{cx:.4f} {cy:.4f} {DESK_TOP_Z + hz:.4f}" rgba="0.92 0.16 0.16 0.22" '
            f'contype="0" conaffinity="0"/>'
        )
    zones_xml = "\n".join(zones_xml_parts)

    path_xml_parts: list[str] = []
    if safe_path:
        step = max(1, len(safe_path) // 18)
        for i, pt in enumerate(safe_path[::step]):
            path_xml_parts.append(
                f'    <geom name="safe_wp_{i}" type="sphere" size="0.009" '
                f'pos="{pt[0]:.4f} {pt[1]:.4f} {pt[2]:.4f}" rgba="0.10 0.78 0.38 0.88" '
                f'contype="0" conaffinity="0"/>'
            )
    if naive_path:
        step = max(1, len(naive_path) // 14)
        for i, pt in enumerate(naive_path[::step]):
            path_xml_parts.append(
                f'    <geom name="naive_wp_{i}" type="sphere" size="0.007" '
                f'pos="{pt[0]:.4f} {pt[1]:.4f} {pt[2]:.4f}" rgba="0.90 0.22 0.22 0.50" '
                f'contype="0" conaffinity="0"/>'
            )
    paths_xml = "\n".join(path_xml_parts)

    xml = f"""<mujoco model="desk_safety_panda_libero">
  <compiler angle="radian" meshdir="{(PANDA_DIR / 'assets').resolve().as_posix()}" autolimits="true"/>
  <include file="{PANDA_XML.resolve().as_posix()}"/>

  <visual>
    <headlight diffuse="0.65 0.65 0.65" ambient="0.32 0.33 0.36" specular="0.15 0.15 0.15"/>
    <rgba haze="0.92 0.94 0.97 1"/>
    <global azimuth="135" elevation="-24" offwidth="1280" offheight="720"/>
  </visual>

  <asset>
    <texture name="tex_floor" type="2d" builtin="checker" rgb1="0.84 0.85 0.87" rgb2="0.76 0.78 0.81" width="512" height="512"/>
    <material name="mat_floor" texture="tex_floor" texrepeat="6 6" reflectance="0.08"/>
    <texture name="tex_wood" type="2d" builtin="gradient" rgb1="0.74 0.57 0.39" rgb2="0.61 0.44 0.28" width="256" height="256"/>
    <material name="mat_wood" texture="tex_wood" specular="0.18" shininess="0.22"/>
    <material name="mat_metal" specular="0.65" shininess="0.55" reflectance="0.12"/>
    <material name="mat_ceramic" specular="0.55" shininess="0.65"/>
  </asset>

  <worldbody>
    <light pos="0.35 -0.55 1.85" dir="-0.1 0.25 -1" diffuse="0.85 0.84 0.80" specular="0.25 0.25 0.25" castshadow="true"/>
    <light pos="0.95 0.65 1.65" dir="-0.3 -0.2 -1" diffuse="0.45 0.48 0.54" specular="0.1 0.1 0.1" castshadow="false"/>

    <!-- 房间地面与背景墙（LIBERO 桌面实验台氛围） -->
    <geom name="floor" type="plane" size="3.0 3.0 0.05" pos="0.4 0 -0.75" material="mat_floor"/>
    <geom name="back_wall" type="box" size="0.04 2.6 1.5" pos="1.35 0 0.75" rgba="0.90 0.91 0.93 1" contype="0" conaffinity="0"/>

    <!-- Panda 金属底座立柱 -->
    <geom name="pedestal" type="box" size="0.14 0.14 0.375" pos="-0.02 0 -0.375" rgba="0.26 0.28 0.31 1"/>

    <!-- LIBERO 风格木质实验桌面（顶面 z = 0.0） -->
    <geom name="table_top" type="box" size="{DESK_HALF_X:.4f} {DESK_HALF_Y:.4f} 0.024" pos="{DESK_CENTER_X:.4f} {DESK_CENTER_Y:.4f} -0.024" material="mat_wood" friction="1.2 0.02 0.01"/>
    <geom name="table_leg_fl" type="cylinder" size="0.026 0.351" pos="{DESK_CENTER_X + DESK_HALF_X - 0.05:.4f} {DESK_CENTER_Y - DESK_HALF_Y + 0.05:.4f} -0.399" rgba="0.22 0.23 0.26 1"/>
    <geom name="table_leg_fr" type="cylinder" size="0.026 0.351" pos="{DESK_CENTER_X + DESK_HALF_X - 0.05:.4f} {DESK_CENTER_Y + DESK_HALF_Y - 0.05:.4f} -0.399" rgba="0.22 0.23 0.26 1"/>
    <geom name="table_leg_bl" type="cylinder" size="0.026 0.351" pos="{DESK_CENTER_X - DESK_HALF_X + 0.05:.4f} {DESK_CENTER_Y - DESK_HALF_Y + 0.05:.4f} -0.399" rgba="0.22 0.23 0.26 1"/>
    <geom name="table_leg_br" type="cylinder" size="0.026 0.351" pos="{DESK_CENTER_X - DESK_HALF_X + 0.05:.4f} {DESK_CENTER_Y + DESK_HALF_Y - 0.05:.4f} -0.399" rgba="0.22 0.23 0.26 1"/>

    <!-- VLM 虚拟俯拍相机（放在桌面上方偏前，避免被机械臂肩肘遮挡）& 渲染视角相机 -->
    <camera name="vlm_overhead_cam" pos="0.82 0.00 0.82" xyaxes="0 1 0 -0.82 0 0.57" fovy="52"/>
    <camera name="showcase_cam" pos="0.28 -0.92 0.68" xyaxes="0.96 0.28 0 -0.14 0.48 0.86" fovy="46"/>

    <!-- 桌面物体 -->
{objects_xml}

    <!-- 深度相机估计的物体 3D 可视化坐标系（红 X / 绿 Y / 蓝 Z） -->
{frames_xml}

    <!-- 安全禁行区（红色半透明柱） -->
{zones_xml}

    <!-- 路径航点（绿色=安全绕行，红色=直线对比） -->
{paths_xml}
  </worldbody>
</mujoco>
"""
    target = Path(output_path) if output_path else GENERATED_XML
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(xml, encoding="utf-8")
    return target
