"""程序化 MuJoCo 3D 场景生成器：支持用户通过 JSON 布局文件自由定义桌上物体与位置。

设计原则：
- 结合 data/object_catalog.json 自动生成每个物体的 3D 几何与物理属性；
- 自动校验物体位于桌面及机械臂可达工作空间内，且初始不重叠；
- 为每个非目标物体预留动态 3D 禁行区（红色半透明柱）与路径航点标记槽位。
"""
import json
import math
from pathlib import Path

from safety.core import CATALOG_FILE, ROOT, InputError, reload_object_catalog

COLOR_RGBA = {
    "white": "0.95 0.95 0.96 1",
    "red": "0.82 0.22 0.20 1",
    "blue": "0.22 0.48 0.85 1",
    "green": "0.24 0.66 0.36 1",
    "black": "0.14 0.15 0.17 1",
    "silver": "0.74 0.76 0.80 1",
    "brown": "0.56 0.38 0.24 1",
    "yellow": "0.90 0.76 0.22 1",
    "gray": "0.52 0.55 0.60 1",
    "transparent": "0.82 0.90 0.96 0.55",
    "unknown": "0.70 0.72 0.75 1",
}

ROBOT_BASE_XY = (0.0, -0.34)
DESK_X_LIMITS = (-0.42, 0.42)
DESK_Y_LIMITS = (-0.18, 0.26)
REACH_MIN = 0.22
REACH_MAX = 0.66
MAX_WAYPOINT_MARKERS = 28


def load_catalog() -> dict:
    cats = reload_object_catalog(CATALOG_FILE)
    if cats:
        return cats
    if CATALOG_FILE.is_file():
        return json.loads(CATALOG_FILE.read_text(encoding="utf-8-sig")).get("categories", {})
    return {}


def load_layout(layout_path: Path) -> dict:
    """读取并校验用户自定义 JSON 桌面布局文件。"""
    path = Path(layout_path)
    if not path.is_file():
        raise InputError(f"找不到布局文件：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InputError(f"布局 JSON 解析失败：{path}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("objects"), list) or not data["objects"]:
        raise InputError("布局文件必须包含非空 objects 数组。")
    return data


def _object_spec(obj: dict, catalog: dict) -> dict:
    cat = obj.get("category", "box")
    entry = catalog.get(cat, {})
    sim_model = dict(entry.get("sim_model") or {})
    size = list(obj.get("size") or sim_model.get("size") or [0.04, 0.04, 0.04])
    shape = obj.get("shape") or sim_model.get("shape") or "box"
    mass = float(obj.get("mass") or sim_model.get("mass") or 0.25)
    grasp_ratio = float(sim_model.get("grasp_height_ratio", 0.6))
    grasp_offset = list(obj.get("grasp_offset_local") or sim_model.get("grasp_offset_local") or [0.0, 0.0, 0.0])
    color = obj.get("color") or sim_model.get("default_color") or "white"
    rgba = COLOR_RGBA.get(str(color).lower(), COLOR_RGBA["unknown"])
    return {
        "shape": shape,
        "size": [float(size[0]), float(size[1]), float(size[2])],
        "mass": mass,
        "grasp_ratio": grasp_ratio,
        "grasp_offset_local": [float(grasp_offset[0]), float(grasp_offset[1]), float(grasp_offset[2])],
        "rgba": rgba,
        "mesh_file": obj.get("mesh_file") or sim_model.get("mesh_file"),
        "mesh_scale": obj.get("mesh_scale") or sim_model.get("mesh_scale") or [1.0, 1.0, 1.0],
    }


def euler_xyz_to_matrix(rx_deg: float, ry_deg: float, rz_deg: float) -> list[list[float]]:
    """按 MuJoCo 默认 intrinsic XYZ（度）计算 3x3 旋转矩阵 R = Rx @ Ry @ Rz。"""
    rx, ry, rz = math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    return [
        [cy * cz, -cy * sz, sy],
        [sx * sy * cz + cx * sz, -sx * sy * sz + cx * cz, -sx * cy],
        [-cx * sy * cz + sx * sz, cx * sy * sz + sx * cz, cx * cy],
    ]


def rotated_aabb_half_extents(size: list[float], rot_deg: list[float]) -> list[float]:
    """计算局部半尺寸 (hx, hy, hz) 经欧拉角 rot_deg 旋转后的世界坐标 AABB 半尺寸。"""
    rx, ry, rz = float(rot_deg[0]), float(rot_deg[1]), float(rot_deg[2])
    hx, hy, hz = float(size[0]), float(size[1]), float(size[2])
    if abs(rx) < 1e-6 and abs(ry) < 1e-6 and abs(rz) < 1e-6:
        return [hx, hy, hz]
    m = euler_xyz_to_matrix(rx, ry, rz)
    return [
        round(abs(m[0][0]) * hx + abs(m[0][1]) * hy + abs(m[0][2]) * hz, 5),
        round(abs(m[1][0]) * hx + abs(m[1][1]) * hy + abs(m[1][2]) * hz, 5),
        round(abs(m[2][0]) * hx + abs(m[2][1]) * hy + abs(m[2][2]) * hz, 5),
    ]


def _parse_rot_deg(raw_rot) -> list[float]:
    if raw_rot is None:
        return [0.0, 0.0, 0.0]
    if not isinstance(raw_rot, list) or len(raw_rot) != 3:
        raise InputError("物体旋转参数 rot 必须为包含 3 个角度（度）的数组：[rx, ry, rz]。")
    return [round(float(raw_rot[0]), 2), round(float(raw_rot[1]), 2), round(float(raw_rot[2]), 2)]


def validate_layout_geometry(layout: dict, catalog: dict) -> list[dict]:
    """校验所有物体位置在桌面可达范围内且互不重叠，返回规范化物体清单。"""
    placed = []
    seen_ids = set()
    for raw in layout["objects"]:
        oid = str(raw.get("id", "")).strip()
        if not oid or oid in seen_ids:
            raise InputError(f"布局中物体 id 非法或重复：{oid!r}")
        seen_ids.add(oid)
        pos = raw.get("pos")
        if not isinstance(pos, list) or len(pos) < 2:
            raise InputError(f"物体 {oid} 必须提供二维桌面坐标 pos: [x, y]。")
        x, y = float(pos[0]), float(pos[1])
        if not (DESK_X_LIMITS[0] <= x <= DESK_X_LIMITS[1] and DESK_Y_LIMITS[0] <= y <= DESK_Y_LIMITS[1]):
            raise InputError(f"物体 {oid} 坐标 ({x:.2f}, {y:.2f}) 超出桌面有效范围 X{DESK_X_LIMITS} Y{DESK_Y_LIMITS}。")
        dist = math.hypot(x - ROBOT_BASE_XY[0], y - ROBOT_BASE_XY[1])
        if not (REACH_MIN <= dist <= REACH_MAX):
            raise InputError(f"物体 {oid} 距机械臂基座 {dist:.2f}m，超出舒适可达半径 [{REACH_MIN}, {REACH_MAX}]m。")
        spec = _object_spec(raw, catalog)
        rot_deg = _parse_rot_deg(raw.get("rot"))
        world_size = rotated_aabb_half_extents(spec["size"], rot_deg)
        hx, hy, _ = world_size
        for other in placed:
            ox, oy = other["pos_xy"]
            ohx, ohy, _ = other["world_size"]
            if abs(x - ox) < (hx + ohx + 0.015) and abs(y - oy) < (hy + ohy + 0.015):
                raise InputError(f"布局中物体 {oid} 与 {other['id']} 初始位置重叠，请调整坐标。")
        placed.append({
            "id": oid,
            "raw": raw,
            "pos_xy": (x, y),
            "pos_z_override": float(pos[2]) if len(pos) >= 3 and pos[2] is not None else None,
            "rot_deg": rot_deg,
            "world_size": world_size,
            "spec": spec,
        })
    return placed


def _build_object_geoms(oid: str, raw: dict, spec: dict) -> tuple[str, float]:
    """根据物体形状模板生成 MuJoCo geom XML 片段，返回 (xml_fragment, body_center_z)。"""
    shape = spec["shape"]
    hx, hy, hz = spec["size"]
    rgba = spec["rgba"]
    mass = spec["mass"]

    if shape == "mug":
        top_geom = (
            f'<geom name="g_{oid}_liquid" type="cylinder" pos="0 0 {hz - 0.003:.4f}" size="{hx * 0.86:.4f} 0.004" rgba="0.16 0.52 0.86 1" contype="0" conaffinity="0"/>'
            if raw.get("contains_liquid") is True else
            f'<geom name="g_{oid}_empty" type="cylinder" pos="0 0 {hz - 0.003:.4f}" size="{hx * 0.84:.4f} 0.003" rgba="0.45 0.47 0.50 1" contype="0" conaffinity="0"/>'
        )
        geoms = [
            f'<geom name="g_{oid}_body" type="cylinder" size="{hx:.4f} {hz:.4f}" rgba="{rgba}" mass="{mass:.3f}" friction="1.2 0.02 0.01"/>',
            f'<geom name="g_{oid}_handle" type="box" pos="{hx + 0.012:.4f} 0 0" size="0.014 0.007 {hz * 0.55:.4f}" rgba="{rgba}" contype="0" conaffinity="0"/>',
            top_geom,
        ]
        return "\n        ".join(geoms), hz

    if shape == "lidded_mug":
        geoms = [
            f'<geom name="g_{oid}_body" type="cylinder" size="{hx:.4f} {hz * 0.86:.4f}" pos="0 0 {-hz * 0.14:.4f}" rgba="{rgba}" mass="{mass:.3f}" friction="1.2 0.02 0.01"/>',
            f'<geom name="g_{oid}_handle" type="box" pos="{hx + 0.012:.4f} 0 {-hz * 0.12:.4f}" size="0.014 0.007 {hz * 0.48:.4f}" rgba="{rgba}" contype="0" conaffinity="0"/>',
            f'<geom name="g_{oid}_lid" type="cylinder" pos="0 0 {hz * 0.78:.4f}" size="{hx * 1.06:.4f} {hz * 0.14:.4f}" rgba="0.88 0.90 0.94 1" contype="0" conaffinity="0"/>',
            f'<geom name="g_{oid}_knob" type="sphere" pos="0 0 {hz * 0.96:.4f}" size="{hx * 0.28:.4f}" rgba="0.22 0.48 0.85 1" contype="0" conaffinity="0"/>',
        ]
        return "\n        ".join(geoms), hz

    if shape == "mesh" and spec.get("mesh_file"):
        return (
            f'<geom name="g_{oid}_mesh" type="mesh" mesh="mesh_{oid}" rgba="{rgba}" mass="{mass:.3f}" friction="1.1 0.02 0.01"/>'
        ), hz

    if shape == "sphere":
        return f'<geom name="g_{oid}_body" type="sphere" size="{hx:.4f}" rgba="{rgba}" mass="{mass:.3f}" friction="1.1 0.02 0.01"/>', hx

    if shape == "bottle":
        geoms = [
            f'<geom name="g_{oid}_body" type="cylinder" size="{hx:.4f} {hz * 0.72:.4f}" pos="0 0 {-hz * 0.28:.4f}" rgba="{rgba}" mass="{mass:.3f}" friction="1.1 0.02 0.01"/>',
            f'<geom name="g_{oid}_neck" type="cylinder" size="{hx * 0.48:.4f} {hz * 0.24:.4f}" pos="0 0 {hz * 0.64:.4f}" rgba="{rgba}" contype="0" conaffinity="0"/>',
            f'<geom name="g_{oid}_cap" type="cylinder" size="{hx * 0.52:.4f} 0.010" pos="0 0 {hz * 0.92:.4f}" rgba="0.15 0.16 0.18 1" contype="0" conaffinity="0"/>',
        ]
        return "\n        ".join(geoms), hz

    if shape == "laptop":
        geoms = [
            f'<geom name="g_{oid}_base" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" rgba="{rgba}" mass="{mass:.3f}"/>',
            f'<geom name="g_{oid}_kbd" type="box" pos="0 -0.006 {hz + 0.001:.4f}" size="{hx * 0.84:.4f} {hy * 0.64:.4f} 0.002" rgba="0.20 0.22 0.26 1" contype="0" conaffinity="0"/>',
            f'<geom name="g_{oid}_lid" type="box" pos="0 {hy + 0.012:.4f} {hy * 0.88:.4f}" euler="74 0 0" size="{hx:.4f} {hy * 0.92:.4f} 0.005" rgba="{rgba}" contype="0" conaffinity="0"/>',
            f'<geom name="g_{oid}_scr" type="box" pos="0 {hy + 0.006:.4f} {hy * 0.88:.4f}" euler="74 0 0" size="{hx * 0.90:.4f} {hy * 0.80:.4f} 0.003" rgba="0.10 0.14 0.22 1" contype="0" conaffinity="0"/>',
        ]
        return "\n        ".join(geoms), hz

    if shape == "power_strip":
        geoms = [
            f'<geom name="g_{oid}_base" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" rgba="{rgba}" mass="{mass:.3f}"/>',
            f'<geom name="g_{oid}_s1" type="box" pos="-0.045 0 {hz + 0.001:.4f}" size="0.014 0.012 0.002" rgba="0.22 0.24 0.28 1" contype="0" conaffinity="0"/>',
            f'<geom name="g_{oid}_s2" type="box" pos="0.000 0 {hz + 0.001:.4f}" size="0.014 0.012 0.002" rgba="0.22 0.24 0.28 1" contype="0" conaffinity="0"/>',
            f'<geom name="g_{oid}_s3" type="box" pos="0.045 0 {hz + 0.001:.4f}" size="0.014 0.012 0.002" rgba="0.22 0.24 0.28 1" contype="0" conaffinity="0"/>',
            f'<geom name="g_{oid}_led" type="sphere" pos="{hx - 0.016:.4f} 0 {hz + 0.003:.4f}" size="0.005" rgba="0.12 0.55 1.0 1" contype="0" conaffinity="0"/>',
        ]
        return "\n        ".join(geoms), hz

    if shape == "phone":
        geoms = [
            f'<geom name="g_{oid}_body" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" rgba="{rgba}" mass="{mass:.3f}"/>',
            f'<geom name="g_{oid}_scr" type="box" pos="0 0 {hz + 0.0008:.4f}" size="{hx * 0.88:.4f} {hy * 0.88:.4f} 0.001" rgba="0.16 0.22 0.34 1" contype="0" conaffinity="0"/>',
        ]
        return "\n        ".join(geoms), hz

    if shape == "plant":
        geoms = [
            f'<geom name="g_{oid}_pot" type="cylinder" size="{hx * 0.78:.4f} {hz * 0.52:.4f}" pos="0 0 {-hz * 0.48:.4f}" rgba="0.72 0.44 0.28 1" mass="{mass:.3f}"/>',
            f'<geom name="g_{oid}_leaf1" type="sphere" pos="0 0 {hz * 0.35:.4f}" size="{hx * 0.88:.4f}" rgba="0.20 0.62 0.28 1" contype="0" conaffinity="0"/>',
            f'<geom name="g_{oid}_leaf2" type="sphere" pos="{hx * 0.4:.4f} {hy * 0.3:.4f} {hz * 0.55:.4f}" size="{hx * 0.55:.4f}" rgba="0.28 0.72 0.34 1" contype="0" conaffinity="0"/>',
        ]
        return "\n        ".join(geoms), hz

    if shape == "knife":
        # -X 端为深色防滑手柄（安全抓取区），+X 端为银色刀刃（禁止夹持区）
        geoms = [
            f'<geom name="g_{oid}_handle" type="box" pos="{-hx * 0.48:.4f} 0 0" size="{hx * 0.50:.4f} {hy:.4f} {hz:.4f}" rgba="0.22 0.18 0.16 1" mass="{mass * 0.65:.3f}" friction="1.3 0.02 0.01"/>',
            f'<geom name="g_{oid}_blade" type="box" pos="{hx * 0.48:.4f} 0 0" size="{hx * 0.50:.4f} {hy * 0.72:.4f} {hz * 0.35:.4f}" rgba="0.82 0.85 0.90 1" mass="{mass * 0.35:.3f}" friction="0.8 0.02 0.01"/>',
            f'<geom name="g_{oid}_guard" type="box" pos="0 0 0" size="0.005 {hy * 1.15:.4f} {hz * 1.15:.4f}" rgba="0.86 0.64 0.16 1" contype="0" conaffinity="0"/>',
        ]
        return "\n        ".join(geoms), hz

    if shape == "scissors":
        # -X 端为彩色指环手柄（安全抓取区），+X 端为银色剪刃
        geoms = [
            f'<geom name="g_{oid}_handle" type="box" pos="{-hx * 0.46:.4f} 0 0" size="{hx * 0.48:.4f} {hy:.4f} {hz:.4f}" rgba="{rgba}" mass="{mass * 0.6:.3f}" friction="1.3 0.02 0.01"/>',
            f'<geom name="g_{oid}_blade1" type="box" pos="{hx * 0.46:.4f} {hy * 0.18:.4f} 0" euler="0 0 4" size="{hx * 0.50:.4f} {hy * 0.30:.4f} {hz * 0.35:.4f}" rgba="0.82 0.85 0.90 1" mass="{mass * 0.2:.3f}"/>',
            f'<geom name="g_{oid}_blade2" type="box" pos="{hx * 0.46:.4f} {-hy * 0.18:.4f} 0" euler="0 0 -4" size="{hx * 0.50:.4f} {hy * 0.30:.4f} {hz * 0.35:.4f}" rgba="0.76 0.80 0.86 1" mass="{mass * 0.2:.3f}"/>',
        ]
        return "\n        ".join(geoms), hz

    if shape == "cylinder":
        return f'<geom name="g_{oid}_body" type="cylinder" size="{hx:.4f} {hz:.4f}" rgba="{rgba}" mass="{mass:.3f}" friction="1.1 0.02 0.01"/>', hz

    return f'<geom name="g_{oid}_body" type="box" size="{hx:.4f} {hy:.4f} {hz:.4f}" rgba="{rgba}" mass="{mass:.3f}" friction="1.1 0.02 0.01"/>', hz


def build_mjcf_xml(layout: dict, catalog: dict | None = None) -> tuple[str, list[dict]]:
    """根据布局字典动态生成 MuJoCo MJCF XML，返回 (xml_string, placed_objects)。"""
    cat = catalog if catalog is not None else load_catalog()
    placed = validate_layout_geometry(layout, cat)

    obj_bodies = []
    zone_geoms = []
    mesh_assets = []
    for item in placed:
        oid = item["id"]
        x, y = item["pos_xy"]
        geom_xml, cz = _build_object_geoms(oid, item["raw"], item["spec"])
        if item["spec"]["shape"] == "mesh" and item["spec"].get("mesh_file"):
            mpath = Path(item["spec"]["mesh_file"])
            if not mpath.is_absolute():
                mpath = ROOT / mpath
            sc = item["spec"]["mesh_scale"]
            mesh_assets.append(
                f'    <mesh name="mesh_{oid}" file="{mpath.resolve().as_posix()}" '
                f'scale="{sc[0]:.4f} {sc[1]:.4f} {sc[2]:.4f}"/>'
            )
        rx, ry, rz = item["rot_deg"]
        base_z = max(cz, item["world_size"][2])
        z_final = max(base_z + 0.001, item["pos_z_override"]) if item.get("pos_z_override") is not None else (base_z + 0.001)
        item["init_z"] = z_final
        euler_attr = f' euler="{rx:.2f} {ry:.2f} {rz:.2f}"' if (abs(rx) > 1e-4 or abs(ry) > 1e-4 or abs(rz) > 1e-4) else ""
        obj_bodies.append(
            f'    <body name="obj_{oid}" pos="{x:.4f} {y:.4f} {z_final:.4f}"{euler_attr}>\n'
            f'      <freejoint name="fj_{oid}"/>\n'
            f'      {geom_xml}\n'
            f'    </body>'
        )
        # 预留可动态调节尺寸与颜色的禁行区/安全区半透明可视化框
        zone_geoms.append(
            f'    <geom name="zone_{oid}" type="box" pos="{x:.4f} {y:.4f} 0.20" '
            f'size="0.05 0.05 0.20" rgba="0.92 0.18 0.18 0.0" contype="0" conaffinity="0"/>'
        )

    wp_geoms = [
        f'    <geom name="wp_{i}" type="sphere" pos="0 0 -1" size="0.009" '
        f'rgba="0.14 0.78 0.36 0.0" contype="0" conaffinity="0"/>'
        for i in range(MAX_WAYPOINT_MARKERS)
    ]

    xml = f"""<mujoco model="desk_safety_sim">
  <compiler angle="degree" coordinate="local"/>
  <option timestep="0.004" gravity="0 0 -9.81" integrator="implicitfast"/>
  <visual>
    <global offwidth="1280" offheight="960"/>
    <headlight ambient="0.45 0.45 0.45" diffuse="0.55 0.55 0.55" specular="0.2 0.2 0.2"/>
    <rgba haze="0.92 0.94 0.97 1"/>
  </visual>

  <asset>
    <texture name="grid_tex" type="2d" builtin="checker" width="512" height="512" rgb1="0.88 0.90 0.93" rgb2="0.83 0.86 0.90"/>
    <material name="floor_mat" texture="grid_tex" texrepeat="8 8" reflectance="0.08"/>
    <material name="desk_mat" rgba="0.86 0.80 0.72 1" specular="0.15" shininess="0.2"/>
    <material name="arm_dark" rgba="0.20 0.23 0.28 1" specular="0.4" shininess="0.5"/>
    <material name="arm_light" rgba="0.88 0.90 0.93 1" specular="0.4" shininess="0.5"/>
    <material name="arm_accent" rgba="0.18 0.46 0.86 1" specular="0.4" shininess="0.5"/>
{chr(10).join(mesh_assets)}
  </asset>

  <worldbody>
    <light pos="0.3 -0.6 1.4" dir="-0.2 0.4 -1" diffuse="0.58 0.58 0.58" specular="0.20 0.20 0.20" castshadow="true"/>
    <light pos="-0.5 0.4 1.2" dir="0.3 -0.3 -1" diffuse="0.32 0.32 0.35" specular="0.08 0.08 0.08" castshadow="false"/>

    <!-- 地面与桌面（桌面上表面精确位于 z = 0.0） -->
    <geom name="floor" type="plane" pos="0 0 -0.72" size="3 3 0.1" material="floor_mat"/>
    <geom name="desk_top" type="box" pos="0 0.02 -0.02" size="0.54 0.42 0.02" material="desk_mat" friction="1.0 0.02 0.01"/>
    <geom name="desk_leg1" type="box" pos="-0.48 -0.34 -0.38" size="0.025 0.025 0.34" material="arm_dark"/>
    <geom name="desk_leg2" type="box" pos="0.48 -0.34 -0.38" size="0.025 0.025 0.34" material="arm_dark"/>
    <geom name="desk_leg3" type="box" pos="-0.48 0.38 -0.38" size="0.025 0.025 0.34" material="arm_dark"/>
    <geom name="desk_leg4" type="box" pos="0.48 0.38 -0.38" size="0.025 0.025 0.34" material="arm_dark"/>

    <!-- 双视角相机：desk_cam 俯斜拍桌面（无机械臂遮挡，左侧=-X，右侧=+X）；overview_cam 3/4 等轴测录屏 -->
    <camera name="desk_cam" pos="0.0 -0.14 0.86" xyaxes="1 0 0 0 0.96 0.28" fovy="52"/>
    <camera name="overview_cam" pos="0.68 -0.66 0.60" xyaxes="0.70 0.71 0 -0.38 0.37 0.85" fovy="46"/>

    <!-- 6 自由度串联机械臂 + 两指平行夹爪 -->
    <body name="robot_base" pos="{ROBOT_BASE_XY[0]:.4f} {ROBOT_BASE_XY[1]:.4f} 0.0">
      <geom type="cylinder" pos="0 0 0.04" size="0.068 0.04" material="arm_dark"/>
      <body name="link1" pos="0 0 0.08">
        <joint name="j1" type="hinge" axis="0 0 1" range="-170 170" damping="2.0"/>
        <geom type="cylinder" pos="0 0 0.055" size="0.048 0.055" material="arm_light"/>
        <body name="link2" pos="0 0 0.11">
          <joint name="j2" type="hinge" axis="0 1 0" range="-125 125" damping="2.0"/>
          <geom type="capsule" fromto="0 0 0 0 0 0.34" size="0.036" material="arm_light"/>
          <geom type="cylinder" pos="0 0 0" euler="90 0 0" size="0.042 0.045" material="arm_accent"/>
          <body name="link3" pos="0 0 0.34">
            <joint name="j3" type="hinge" axis="0 1 0" range="-150 150" damping="1.5"/>
            <geom type="capsule" fromto="0 0 0 0 0 0.30" size="0.030" material="arm_light"/>
            <geom type="cylinder" pos="0 0 0" euler="90 0 0" size="0.036 0.038" material="arm_accent"/>
            <body name="link4" pos="0 0 0.30">
              <joint name="j4" type="hinge" axis="0 0 1" range="-170 170" damping="1.0"/>
              <geom type="cylinder" pos="0 0 0.035" size="0.026 0.035" material="arm_dark"/>
              <body name="link5" pos="0 0 0.07">
                <joint name="j5" type="hinge" axis="0 1 0" range="-150 150" damping="1.0"/>
                <geom type="cylinder" pos="0 0 0" euler="90 0 0" size="0.028 0.032" material="arm_accent"/>
                <geom type="capsule" fromto="0 0 0 0 0 0.065" size="0.022" material="arm_light"/>
                <body name="link6" pos="0 0 0.065">
                  <joint name="j6" type="hinge" axis="0 0 1" range="-175 175" damping="0.6"/>
                  <!-- 手掌与末端抓取参考点 ee_site（两指最大张开内距 9.8 cm，避免释放退刀时刮碰水杯） -->
                  <geom name="palm" type="box" pos="0 0 0.015" size="0.062 0.020 0.014" material="arm_dark"/>
                  <site name="ee_site" pos="0 0 0.075" size="0.008" rgba="0.15 0.85 0.35 0.8"/>
                  <body name="finger_left" pos="-0.056 0 0.030">
                    <joint name="j_grip_l" type="slide" axis="1 0 0" range="0.0 0.048" damping="0.4"/>
                    <geom name="g_finger_l" type="box" pos="0 0 0.032" size="0.007 0.014 0.032" material="arm_dark" friction="1.4 0.02 0.01"/>
                  </body>
                  <body name="finger_right" pos="0.056 0 0.030">
                    <joint name="j_grip_r" type="slide" axis="-1 0 0" range="0.0 0.048" damping="0.4"/>
                    <geom name="g_finger_r" type="box" pos="0 0 0.032" size="0.007 0.014 0.032" material="arm_dark" friction="1.4 0.02 0.01"/>
                  </body>
                </body>
              </body>
            </body>
          </body>
        </body>
      </body>
    </body>

    <!-- 用户自定义桌面物体 -->
{chr(10).join(obj_bodies)}

    <!-- 动态 3D 禁行区与规划航点可视化 -->
{chr(10).join(zone_geoms)}
{chr(10).join(wp_geoms)}
  </worldbody>

  <actuator>
    <position name="act_j1" joint="j1" kp="220" kv="28" ctrlrange="-2.96 2.96"/>
    <position name="act_j2" joint="j2" kp="260" kv="34" ctrlrange="-2.18 2.18"/>
    <position name="act_j3" joint="j3" kp="220" kv="28" ctrlrange="-2.61 2.61"/>
    <position name="act_j4" joint="j4" kp="140" kv="18" ctrlrange="-2.96 2.96"/>
    <position name="act_j5" joint="j5" kp="140" kv="18" ctrlrange="-2.61 2.61"/>
    <position name="act_j6" joint="j6" kp="90" kv="12" ctrlrange="-3.05 3.05"/>
    <position name="act_grip_l" joint="j_grip_l" kp="80" kv="8" ctrlrange="0.0 0.048"/>
    <position name="act_grip_r" joint="j_grip_r" kp="80" kv="8" ctrlrange="0.0 0.048"/>
  </actuator>
</mujoco>
"""
    return xml, placed
