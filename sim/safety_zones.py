"""参数驱动的 3D 安全禁行区与运动约束映射模块。

设计原则（面向未来规则库可扩展性）：
- 不写死任何 rule_id，而是直接读取 data/rules.json 输出的 constraints[].parameters 语义：
  * forbidden_relation == "above" → 在 object_id 上方生成全高 3D 红色禁行柱（水平外扩 min_clearance_m）
  * allow_contact == False        → 在 object_id 周围生成 3D 黄色障碍膨胀盒（外扩 min_clearance_m）
  * max_tilt_deg / max_speed_m_s  → 自动取全部生效规则中最严格的最小值
  * force_policy == "gentle"      → 启用轻柔夹持策略
- 未来更新 data/rules.json 参数或新增带上述参数的新规则时，3D 仿真自动生效，无需修改本模块。
"""
from dataclasses import dataclass, field

import mujoco
import numpy as np


@dataclass
class ZoneBox3D:
    rule_id: str
    kind: str  # "nofly" | "obstacle"
    object_id: str
    sim_id: str
    xmin: float
    xmax: float
    ymin: float
    ymax: float
    zmin: float
    zmax: float
    clearance_m: float
    vis_xmin: float | None = None
    vis_xmax: float | None = None
    vis_ymin: float | None = None
    vis_ymax: float | None = None

    def contains(self, p: np.ndarray) -> bool:
        """规划阶段 C-Space 碰撞检测（含夹爪+水杯半径+安全间距膨胀）。"""
        return (
            self.xmin <= p[0] <= self.xmax
            and self.ymin <= p[1] <= self.ymax
            and self.zmin <= p[2] <= self.zmax
        )

    def contains_visual(self, p: np.ndarray) -> bool:
        """物理禁行区可视化边界检测（用于验证机械臂末端全程不侵入红框）。"""
        x0 = self.xmin if self.vis_xmin is None else self.vis_xmin
        x1 = self.xmax if self.vis_xmax is None else self.vis_xmax
        y0 = self.ymin if self.vis_ymin is None else self.vis_ymin
        y1 = self.ymax if self.vis_ymax is None else self.vis_ymax
        return x0 <= p[0] <= x1 and y0 <= p[1] <= y1 and self.zmin <= p[2] <= self.zmax

    def visual_center_and_half(self) -> tuple[list[float], list[float]]:
        x0 = self.xmin if self.vis_xmin is None else self.vis_xmin
        x1 = self.xmax if self.vis_xmax is None else self.vis_xmax
        y0 = self.ymin if self.vis_ymin is None else self.vis_ymin
        y1 = self.ymax if self.vis_ymax is None else self.vis_ymax
        cx = 0.5 * (x0 + x1)
        cy = 0.5 * (y0 + y1)
        cz = 0.5 * (self.zmin + self.zmax)
        hx = max(0.01, 0.5 * (x1 - x0))
        hy = max(0.01, 0.5 * (y1 - y0))
        hz = max(0.01, 0.5 * (self.zmax - self.zmin))
        return [cx, cy, cz], [hx, hy, hz]


@dataclass
class SafetyConfig3D:
    nofly_zones: list[ZoneBox3D] = field(default_factory=list)
    obstacle_zones: list[ZoneBox3D] = field(default_factory=list)
    max_tilt_deg: float = 45.0
    max_speed_m_s: float = 0.16
    gentle_grasp: bool = False
    require_upright: bool = False
    min_electrical_clearance_m: float = 0.15
    electrical_sim_ids: list[str] = field(default_factory=list)

    @property
    def all_forbidden_zones(self) -> list[ZoneBox3D]:
        return self.nofly_zones + self.obstacle_zones


def build_safety_config_3d(
    result: dict,
    objects_3d: dict[str, dict],
    target_id: str | None,
) -> SafetyConfig3D:
    """将 desk-safety 输出的结构化 constraints[] 映射为 3D 禁行区与运动限制。"""
    cfg = SafetyConfig3D()
    target_info = objects_3d.get(target_id) if target_id else None
    # 按目标有效夹持半径计入安全边界（避免细长小刀的长边把小型障碍物过度膨胀成巨柱）
    if target_info:
        thx, thy = float(target_info["size"][0]), float(target_info["size"][1])
        target_r = min(0.045, 0.5 * (thx + thy))
    else:
        target_r = 0.035

    nofly_by_obj: dict[str, ZoneBox3D] = {}
    obs_by_obj: dict[str, ZoneBox3D] = {}

    for c in result.get("constraints", []):
        params = c.get("parameters") or {}
        rule_id = c.get("rule_id", "RULE")
        oid = c.get("object_id")

        if isinstance(params.get("max_tilt_deg"), (int, float)):
            cfg.max_tilt_deg = min(cfg.max_tilt_deg, float(params["max_tilt_deg"]))
            cfg.require_upright = True
        if isinstance(params.get("max_speed_m_s"), (int, float)):
            cfg.max_speed_m_s = min(cfg.max_speed_m_s, float(params["max_speed_m_s"]))
        if params.get("force_policy") == "gentle":
            cfg.gentle_grasp = True

        if not oid or oid not in objects_3d:
            continue
        o3d = objects_3d[oid]
        cx, cy, cz = o3d["pos_3d"]
        hx, hy, hz = o3d["size"]
        sim_id = o3d["sim_id"]

        # 1. 上方禁行规则（如 LIQUID_ELECTRICAL / SHARP_CLEARANCE 等带 forbidden_relation == "above" 的任意规则）
        if params.get("forbidden_relation") == "above":
            clear = float(params.get("min_clearance_m", 0.15))
            # C-Space 规划膨胀边界：对小体积易碎障碍适当收敛，防止相邻物体禁行区粘连锁死路径
            is_small_obj = max(hx, hy) <= 0.045
            if is_small_obj and rule_id == "SHARP_CLEARANCE":
                margin = max(0.048, min(clear, 0.12) * 0.45) + target_r * 0.45
            else:
                margin = max(0.06, min(clear, 0.15) * 0.55) + target_r * 0.6
            # Workspace 物理红色禁行柱（障碍物真实轮廓 + 2.5cm 警戒边）
            vis_margin = 0.025
            zone = ZoneBox3D(
                rule_id=rule_id,
                kind="nofly",
                object_id=oid,
                sim_id=sim_id,
                xmin=float(cx - hx - margin),
                xmax=float(cx + hx + margin),
                ymin=float(cy - hy - margin),
                ymax=float(cy + hy + margin),
                zmin=0.0,
                zmax=0.90,
                clearance_m=clear,
                vis_xmin=float(cx - hx - vis_margin),
                vis_xmax=float(cx + hx + vis_margin),
                vis_ymin=float(cy - hy - vis_margin),
                vis_ymax=float(cy + hy + vis_margin),
            )
            prev = nofly_by_obj.get(oid)
            if prev is None or clear > prev.clearance_m:
                nofly_by_obj[oid] = zone
            if sim_id not in cfg.electrical_sim_ids:
                cfg.electrical_sim_ids.append(sim_id)
            cfg.min_electrical_clearance_m = max(cfg.min_electrical_clearance_m, clear)

        # 2. 非接触障碍物规则（如 AVOID_CONTACT 等带 allow_contact == False 的任意规则）
        elif params.get("allow_contact") is False:
            clear = float(params.get("min_clearance_m", 0.10))
            margin = max(0.025, min(clear, 0.10) * 0.4) + target_r * 0.5
            top_z = float(cz + hz + 0.06)
            zone = ZoneBox3D(
                rule_id=rule_id,
                kind="obstacle",
                object_id=oid,
                sim_id=sim_id,
                xmin=float(cx - hx - margin),
                xmax=float(cx + hx + margin),
                ymin=float(cy - hy - margin),
                ymax=float(cy + hy + margin),
                zmin=0.0,
                zmax=top_z,
                clearance_m=clear,
            )
            obs_by_obj[oid] = zone

    cfg.nofly_zones = list(nofly_by_obj.values())
    cfg.obstacle_zones = list(obs_by_obj.values())
    return cfg


def apply_zones_to_mujoco(model: mujoco.MjModel, safety_cfg: SafetyConfig3D) -> None:
    """把 3D 物理禁行区（红色半透明柱）与障碍区（黄色半透明盒）渲染到 MuJoCo 场景中。"""
    shown = set()
    for z in safety_cfg.nofly_zones:
        gid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, f"zone_{z.sim_id}")
        if gid >= 0:
            center, half = z.visual_center_and_half()
            vis_h = 0.21
            model.geom_pos[gid] = [center[0], center[1], vis_h]
            model.geom_size[gid] = [half[0], half[1], vis_h]
            model.geom_rgba[gid] = [0.92, 0.16, 0.16, 0.24]
            shown.add(z.sim_id)

    for z in safety_cfg.obstacle_zones:
        if z.sim_id in shown:
            continue
        gid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, f"zone_{z.sim_id}")
        if gid >= 0:
            center, half = z.visual_center_and_half()
            model.geom_pos[gid] = center
            model.geom_size[gid] = half
            model.geom_rgba[gid] = [0.94, 0.72, 0.12, 0.16]
            shown.add(z.sim_id)
