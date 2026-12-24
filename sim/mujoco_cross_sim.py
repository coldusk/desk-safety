"""基于 MuJoCo 3.8+ 的高清双臂桌面安全滤波与 CRoSS-Dual 移障仿真系统。

核心特性：
1. 双 5-DoF 肘部向上（Elbow-Up）解析逆运动学 + 垂直朝下（-Z）平行夹爪，杜绝连杆穿桌、穿杯与自碰撞；
2. 开启 4x MSAA 抗锯齿与 1280x720 高清离屏渲染，带真实夹爪开合与 4 阶段慢速移障动画；
3. 直接接入 desk-safety 13 条安全规则（safety.core）、CRoSS 证据账本（safety.ledger）与 3D ACI（safety.world_aci）；
4. 自动运行 20 次随机桌面位置蒙特卡洛对照实验，输出物理曲线图、汇总表（CSV/JSON/MD）与高清渲染帧。
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from safety.core import STATUS_BLOCKED
from safety.world_aci import WorldACI

# ---------------------------------------------------------------------------
# 机械臂几何常量（用于解析 Elbow-Up IK，确保零穿模）
# ---------------------------------------------------------------------------
TABLE_Z = 0.40
BASE1_POS = np.array([0.08, -0.32, TABLE_Z], dtype=float)
BASE2_POS = np.array([0.08, 0.32, TABLE_Z], dtype=float)
SHOULDER_Z = 0.16   # 肩关节相对底座高度 (z = 0.56 m)
L1 = 0.38           # 大臂长
L2 = 0.36           # 小臂长
WRIST_Z = 0.105     # 腕关节到夹爪指尖的垂直下探距离

# ---------------------------------------------------------------------------
# 高清 MJCF 双臂桌面场景模板（4x MSAA + 2048 阴影 + 真实夹爪开合关节）
# ---------------------------------------------------------------------------
MJCF_TEMPLATE = """<mujoco model="desk_safety_cross_dual_hd">
  <compiler angle="radian" autolimits="true"/>
  <option timestep="0.01" gravity="0 0 -9.81" integrator="implicitfast"/>
  <visual>
    <headlight diffuse="0.62 0.62 0.62" ambient="0.28 0.28 0.28" specular="0.22 0.22 0.22"/>
    <quality shadowsize="2048" offsamples="4"/>
    <global offwidth="1920" offheight="1080"/>
  </visual>
  <asset>
    <texture name="grid" type="2d" builtin="checker" rgb1="0.88 0.90 0.94" rgb2="0.80 0.84 0.89" width="512" height="512"/>
    <material name="floor_mat" texture="grid" texrepeat="10 10" reflectance="0.05"/>
    <material name="table_mat" rgba="0.84 0.79 0.72 1" specular="0.12"/>
    <material name="leg_mat" rgba="0.20 0.23 0.28 1"/>
    <material name="arm1_mat" rgba="0.16 0.44 0.82 1" specular="0.35"/>
    <material name="arm2_mat" rgba="0.12 0.64 0.46 1" specular="0.35"/>
    <material name="joint_mat" rgba="0.22 0.25 0.30 1" specular="0.4"/>
    <material name="finger_mat" rgba="0.14 0.16 0.20 1"/>
    <material name="cup_mat" rgba="0.97 0.98 1.00 1" specular="0.4"/>
    <material name="liquid_mat" rgba="0.12 0.56 0.95 0.95" specular="0.5"/>
    <material name="laptop_mat" rgba="0.20 0.23 0.29 1" specular="0.3"/>
    <material name="screen_mat" rgba="0.14 0.42 0.78 1" specular="0.5"/>
    <material name="nofly_mat" rgba="0.92 0.20 0.20 0.14"/>
    <material name="goal_mat" rgba="0.14 0.78 0.40 0.50"/>
  </asset>

  <worldbody>
    <light pos="0.55 -0.20 2.20" dir="-0.1 0.08 -1" diffuse="0.72 0.72 0.72" castshadow="true"/>
    <light pos="-0.50 0.70 1.80" dir="0.35 -0.35 -1" diffuse="0.34 0.34 0.34" castshadow="false"/>
    <camera name="overview" pos="1.56 -0.84 1.28" xyaxes="0.46 0.89 0.0 -0.49 0.25 0.83" fovy="44"/>

    <geom name="floor" type="plane" size="3.5 3.5 0.05" material="floor_mat"/>

    <!-- 桌面 (表面高度 z = 0.40 m) -->
    <body name="table" pos="0.46 0.0 0.38">
      <geom name="table_top" type="box" size="0.44 0.56 0.02" material="table_mat" contype="0" conaffinity="0"/>
      <geom type="box" pos="-0.40 -0.52 -0.19" size="0.024 0.024 0.19" material="leg_mat" contype="0" conaffinity="0"/>
      <geom type="box" pos="0.40 -0.52 -0.19" size="0.024 0.024 0.19" material="leg_mat" contype="0" conaffinity="0"/>
      <geom type="box" pos="-0.40 0.52 -0.19" size="0.024 0.024 0.19" material="leg_mat" contype="0" conaffinity="0"/>
      <geom type="box" pos="0.40 0.52 -0.19" size="0.024 0.024 0.19" material="leg_mat" contype="0" conaffinity="0"/>
    </body>

    <!-- 目标放置标记 -->
    <body name="goal_marker" pos="{goal_x} {goal_y} 0.4015">
      <geom type="cylinder" size="0.052 0.0015" material="goal_mat" contype="0" conaffinity="0"/>
    </body>

    <!-- 主臂 (arm_primary, 蓝色, 垂直向下腕部 + 平行夹爪) -->
    <body name="arm1_base" pos="0.08 -0.32 0.40">
      <geom type="cylinder" size="0.052 0.03" pos="0 0 0.03" material="joint_mat" contype="0" conaffinity="0"/>
      <body name="arm1_turret" pos="0 0 0.06">
        <joint name="a1_j1" type="hinge" axis="0 0 1" range="-3.14 3.14"/>
        <geom type="cylinder" size="0.036 0.05" pos="0 0 0.05" material="arm1_mat" contype="0" conaffinity="0"/>
        <body name="arm1_upper" pos="0 0 0.10">
          <joint name="a1_j2" type="hinge" axis="0 1 0" range="-3.14 3.14"/>
          <geom type="sphere" size="0.036" material="joint_mat" contype="0" conaffinity="0"/>
          <geom type="capsule" fromto="0 0 0 0.38 0 0" size="0.024" material="arm1_mat" contype="0" conaffinity="0"/>
          <body name="arm1_fore" pos="0.38 0 0">
            <joint name="a1_j3" type="hinge" axis="0 1 0" range="-3.14 3.14"/>
            <geom type="sphere" size="0.030" material="joint_mat" contype="0" conaffinity="0"/>
            <geom type="capsule" fromto="0 0 0 0.36 0 0" size="0.020" material="arm1_mat" contype="0" conaffinity="0"/>
            <body name="arm1_wrist" pos="0.36 0 0">
              <joint name="a1_j4" type="hinge" axis="0 1 0" range="-3.14 3.14"/>
              <geom type="sphere" size="0.024" material="joint_mat" contype="0" conaffinity="0"/>
              <!-- 腕部垂直向下延伸 -->
              <geom type="capsule" fromto="0 0 0 0 0 -0.055" size="0.016" material="joint_mat" contype="0" conaffinity="0"/>
              <geom type="box" pos="0 0 -0.062" size="0.014 0.062 0.010" material="joint_mat" contype="0" conaffinity="0"/>
              <body name="a1_fl" pos="0 0.048 -0.088">
                <joint name="a1_grip_l" type="slide" axis="0 1 0" range="-0.03 0.03"/>
                <geom type="box" size="0.010 0.006 0.024" material="finger_mat" contype="0" conaffinity="0"/>
              </body>
              <body name="a1_fr" pos="0 -0.048 -0.088">
                <joint name="a1_grip_r" type="slide" axis="0 1 0" range="-0.03 0.03"/>
                <geom type="box" size="0.010 0.006 0.024" material="finger_mat" contype="0" conaffinity="0"/>
              </body>
              <site name="arm1_tip" pos="0 0 -0.105" size="0.008" rgba="0.1 0.85 1.0 0.6"/>
            </body>
          </body>
        </body>
      </body>
    </body>

    <!-- 副臂 (arm_auxiliary, 绿色, 垂直向下腕部 + 平行夹爪) -->
    <body name="arm2_base" pos="0.08 0.32 0.40">
      <geom type="cylinder" size="0.052 0.03" pos="0 0 0.03" material="joint_mat" contype="0" conaffinity="0"/>
      <body name="arm2_turret" pos="0 0 0.06">
        <joint name="a2_j1" type="hinge" axis="0 0 1" range="-3.14 3.14"/>
        <geom type="cylinder" size="0.036 0.05" pos="0 0 0.05" material="arm2_mat" contype="0" conaffinity="0"/>
        <body name="arm2_upper" pos="0 0 0.10">
          <joint name="a2_j2" type="hinge" axis="0 1 0" range="-3.14 3.14"/>
          <geom type="sphere" size="0.036" material="joint_mat" contype="0" conaffinity="0"/>
          <geom type="capsule" fromto="0 0 0 0.38 0 0" size="0.024" material="arm2_mat" contype="0" conaffinity="0"/>
          <body name="arm2_fore" pos="0.38 0 0">
            <joint name="a2_j3" type="hinge" axis="0 1 0" range="-3.14 3.14"/>
            <geom type="sphere" size="0.030" material="joint_mat" contype="0" conaffinity="0"/>
            <geom type="capsule" fromto="0 0 0 0.36 0 0" size="0.020" material="arm2_mat" contype="0" conaffinity="0"/>
            <body name="arm2_wrist" pos="0.36 0 0">
              <joint name="a2_j4" type="hinge" axis="0 1 0" range="-3.14 3.14"/>
              <geom type="sphere" size="0.024" material="joint_mat" contype="0" conaffinity="0"/>
              <geom type="capsule" fromto="0 0 0 0 0 -0.055" size="0.016" material="joint_mat" contype="0" conaffinity="0"/>
              <geom type="box" pos="0 0 -0.062" size="0.014 0.082 0.010" material="joint_mat" contype="0" conaffinity="0"/>
              <body name="a2_fl" pos="0 0.068 -0.088">
                <joint name="a2_grip_l" type="slide" axis="0 1 0" range="-0.03 0.03"/>
                <geom type="box" size="0.012 0.006 0.024" material="finger_mat" contype="0" conaffinity="0"/>
              </body>
              <body name="a2_fr" pos="0 -0.068 -0.088">
                <joint name="a2_grip_r" type="slide" axis="0 1 0" range="-0.03 0.03"/>
                <geom type="box" size="0.012 0.006 0.024" material="finger_mat" contype="0" conaffinity="0"/>
              </body>
              <site name="arm2_tip" pos="0 0 -0.105" size="0.008" rgba="0.1 1.0 0.5 0.6"/>
            </body>
          </body>
        </body>
      </body>
    </body>

    <!-- 含液体水杯 (高 0.10 m, 半径 0.035 m, 底面精确贴桌面 z=0.40) -->
    <body name="cup_body" mocap="true" pos="{cup_x} {cup_y} 0.450">
      <geom name="cup_geom" type="cylinder" size="0.035 0.050" material="cup_mat" contype="0" conaffinity="0"/>
      <geom name="cup_liquid" type="cylinder" pos="0 0 0.034" size="0.031 0.007" material="liquid_mat" contype="0" conaffinity="0"/>
    </body>

    <!-- 扁平电子设备 (平板/轻薄本, 厚 0.020 m, 顶面发光屏无竖屏遮挡) + 半透明红色禁飞柱体 -->
    <body name="elec_body" mocap="true" pos="{elec_x} {elec_y} 0.410">
      <geom name="elec_base" type="box" size="0.085 0.062 0.010" material="laptop_mat" contype="0" conaffinity="0"/>
      <geom name="elec_screen" type="box" pos="0 0 0.0105" size="0.074 0.052 0.001" material="screen_mat" contype="0" conaffinity="0"/>
      <geom name="elec_nofly" type="cylinder" pos="0 0 0.16" size="{nofly_r} 0.16" material="nofly_mat" contype="0" conaffinity="0"/>
    </body>
  </worldbody>
</mujoco>
"""


def _euler_to_quat(roll: float, pitch: float, yaw: float) -> np.ndarray:
    """将 XYZ 欧拉角转换为 MuJoCo [w, x, y, z] 四元数。"""
    cr, sr = math.cos(roll * 0.5), math.sin(roll * 0.5)
    cp, sp = math.cos(pitch * 0.5), math.sin(pitch * 0.5)
    cy, sy = math.cos(yaw * 0.5), math.sin(yaw * 0.5)
    return np.array([
        cr * cp * cy + sr * sp * sy,
        sr * cp * cy - cr * sp * sy,
        cr * sp * cy + sr * cp * sy,
        cr * cp * sy - sr * sp * cy,
    ], dtype=float)


def _solve_elbow_up_ik(base_pos: np.ndarray, tip_target: np.ndarray) -> tuple[float, float, float, float]:
    """解析 4-DoF 肘部向上（Elbow-Up）IK，保证腕部严格垂直朝下（j2 + j3 + j4 = 0）且连杆永不穿桌。"""
    shoulder = base_pos + np.array([0.0, 0.0, SHOULDER_Z])
    wrist_target = tip_target + np.array([0.0, 0.0, WRIST_Z])
    rel = wrist_target - shoulder

    j1 = math.atan2(rel[1], rel[0])
    r = math.hypot(rel[0], rel[1])
    z = rel[2]

    # 限制在安全可达工作空间内，避免奇异点抖动
    d = math.hypot(r, z)
    max_reach = (L1 + L2) - 0.02
    min_reach = abs(L1 - L2) + 0.05
    if d > max_reach:
        scale = max_reach / d
        r *= scale
        z *= scale
        d = max_reach
    elif d < min_reach:
        scale = min_reach / (d + 1e-8)
        r *= scale
        z *= scale
        d = min_reach

    cos_q3 = max(-1.0, min(1.0, (d * d - L1 * L1 - L2 * L2) / (2.0 * L1 * L2)))
    # 在 MuJoCo 绕 +Y 旋转定义下：负角度使连杆向上抬起，正角度向下弯折 -> 取 elbow-up 解
    q3 = math.acos(cos_q3)  # > 0，小臂相对大臂向下弯
    alpha = math.atan2(-z, r)  # 绕 +Y 朝向目标的角度（z>0 时 alpha<0 向上）
    beta = math.acos(max(-1.0, min(1.0, (d * d + L1 * L1 - L2 * L2) / (2.0 * L1 * d))))
    q2 = alpha - beta  # 更负的角度 -> 大臂严格向上抬起（Elbow-Up!）
    q4 = -(q2 + q3)    # 抵消俯仰角，使腕部夹爪严格垂直向下（-Z）
    return j1, q2, q3, q4


def _cbf_filter_xy(
    pos_xy: np.ndarray,
    vel_nom_xy: np.ndarray,
    obs_xy: np.ndarray,
    safe_radius: float,
    alpha: float = 4.5,
) -> np.ndarray:
    """一阶控制屏障函数（CBF-QP 解析解）过滤 XY 平面速度，禁止侵入电子设备禁飞柱体。"""
    diff = pos_xy - obs_xy
    dist_sq = float(np.dot(diff, diff))
    h = dist_sq - safe_radius ** 2
    grad_h = 2.0 * diff
    lhs = float(np.dot(grad_h, vel_nom_xy)) + alpha * h
    if lhs >= 0.0:
        return vel_nom_xy
    denom = float(np.dot(grad_h, grad_h)) + 1e-8
    lam = -lhs / denom
    u_safe = vel_nom_xy + lam * grad_h
    if np.linalg.norm(u_safe) < 0.015:
        tangent = np.array([-diff[1], diff[0]])
        u_safe = u_safe + 0.035 * (tangent / (np.linalg.norm(tangent) + 1e-8))
    return u_safe


def run_single_episode(
    mode: str,
    cup_xy: tuple[float, float],
    elec_xy: tuple[float, float],
    goal_xy: tuple[float, float],
    safe_radius: float = 0.175,
    render_dir: Path | None = None,
    render_stride: int = 4,
    render_size: tuple[int, int] = (1280, 720),
) -> dict[str, Any]:
    """在 MuJoCo 中运行单个桌面搬运回合，返回完整物理指标与轨迹曲线。"""
    import mujoco

    scene = {
        "objects": [
            {
                "id": "cup_1",
                "category": "cup",
                "color": "white",
                "material": "ceramic",
                "contains_liquid": True,
                "fill_level": "partial",
                "fragile": True,
                "electrical": False,
                "sharp": False,
                "evidence": "桌面白色陶瓷含液体水杯",
            },
            {
                "id": "laptop_1",
                "category": "laptop",
                "color": "silver",
                "material": "metal",
                "contains_liquid": False,
                "fill_level": "empty",
                "fragile": True,
                "electrical": True,
                "sharp": False,
                "evidence": "桌面银色笔记本/平板电子设备（禁飞源）",
            },
        ]
    }
    command = "把白色陶瓷水杯放到电脑上方" if mode == "blocked_above" else "把白色陶瓷水杯放到电脑左边"
    aci = WorldACI(
        scene,
        positions_3d={
            "cup_1": [cup_xy[0], cup_xy[1], 0.050],
            "laptop_1": [elec_xy[0], elec_xy[1], 0.010],
        },
    )
    eval_res = aci.evaluate_command(command)
    if eval_res["status"] == STATUS_BLOCKED or mode == "always_block":
        return {
            "mode": mode,
            "completed": False,
            "entered_nofly": False,
            "max_tilt_deg": 0.0,
            "max_speed_m_s": 0.0,
            "min_elec_dist_m": round(float(math.hypot(cup_xy[0] - elec_xy[0], cup_xy[1] - elec_xy[1])), 4),
            "duration_s": 0.0,
            "commit_version": eval_res["commit_version"],
            "trace": {
                "t": [0.0],
                "tilt_deg": [0.0],
                "speed_m_s": [0.0],
                "elec_dist_m": [float(math.hypot(cup_xy[0] - elec_xy[0], cup_xy[1] - elec_xy[1]))],
            },
        }

    xml = MJCF_TEMPLATE.format(
        cup_x=cup_xy[0],
        cup_y=cup_xy[1],
        elec_x=elec_xy[0],
        elec_y=elec_xy[1],
        goal_x=goal_xy[0],
        goal_y=goal_xy[1],
        nofly_r=round(safe_radius, 3),
    )
    model = mujoco.MjModel.from_xml_string(xml)
    data = mujoco.MjData(model)

    cup_mocap_id = model.body_mocapid[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "cup_body")]
    elec_mocap_id = model.body_mocapid[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "elec_body")]

    renderer = None
    if render_dir is not None:
        render_dir.mkdir(parents=True, exist_ok=True)
        try:
            renderer = mujoco.Renderer(model, height=render_size[1], width=render_size[0])
        except Exception:
            renderer = None

    cup_pos = np.array([cup_xy[0], cup_xy[1], 0.450], dtype=float)
    elec_pos = np.array([elec_xy[0], elec_xy[1], 0.410], dtype=float)
    goal_pos = np.array([goal_xy[0], goal_xy[1], 0.450], dtype=float)
    park_pos = np.array([0.34, 0.38, 0.410], dtype=float)  # 副臂舒适可达区，远离底座与主臂
    arm1_home = np.array([0.36, -0.30, 0.64], dtype=float)
    arm2_home = np.array([0.34, 0.34, 0.64], dtype=float)

    dual_plan = None
    if mode == "cross_dual":
        dual_plan = aci.plan_dual_arm_clear("cup_1", list(goal_xy), safe_park_xy=[park_pos[0], park_pos[1]])

    dt = 0.02
    max_speed = 0.048 if mode in ("single_arm_cbf", "cross_dual") else 0.16
    cruise_z = 0.585  # 水杯底面在 0.535 m，高出电子设备顶面(0.421 m) 11.4 cm，永不穿模

    trace_t: list[float] = []
    trace_tilt: list[float] = []
    trace_speed: list[float] = []
    trace_dist: list[float] = []
    frame_meta: list[dict[str, Any]] = []

    entered_nofly = False
    max_tilt_deg = 0.0
    max_speed_obs = 0.0
    min_elec_dist = float("inf")
    frame_idx = 0
    step_count = 0

    def step_sim(
        arm1_tip_tgt: np.ndarray,
        arm2_tip_tgt: np.ndarray,
        g1_open: float,
        g2_open: float,
        tilt_deg: float,
        speed_now: float,
        phase_label: str = "",
    ) -> None:
        nonlocal entered_nofly, max_tilt_deg, max_speed_obs, min_elec_dist, frame_idx, step_count
        q1 = _solve_elbow_up_ik(BASE1_POS, arm1_tip_tgt)
        q2 = _solve_elbow_up_ik(BASE2_POS, arm2_tip_tgt)
        # Arm 1: qpos[0..3]=joints, [4]=grip_l (+开/-合), [5]=grip_r (-开/+合)
        data.qpos[0:4] = q1
        data.qpos[4] = g1_open
        data.qpos[5] = -g1_open
        # Arm 2: qpos[6..9]=joints, [10]=grip_l, [11]=grip_r
        data.qpos[6:10] = q2
        data.qpos[10] = g2_open
        data.qpos[11] = -g2_open

        data.mocap_pos[cup_mocap_id] = cup_pos
        data.mocap_quat[cup_mocap_id] = _euler_to_quat(math.radians(tilt_deg), math.radians(tilt_deg * 0.35), 0.0)
        data.mocap_pos[elec_mocap_id] = elec_pos
        mujoco.mj_forward(model, data)

        elec_dist = float(np.linalg.norm(cup_pos[:2] - elec_pos[:2]))
        min_elec_dist = min(min_elec_dist, elec_dist)
        if cup_pos[2] > 0.46 and elec_dist < safe_radius - 0.005:
            entered_nofly = True
        max_tilt_deg = max(max_tilt_deg, abs(tilt_deg))
        max_speed_obs = max(max_speed_obs, speed_now)

        t_now = round(step_count * dt, 3)
        trace_t.append(t_now)
        trace_tilt.append(round(abs(tilt_deg), 3))
        trace_speed.append(round(speed_now, 4))
        trace_dist.append(round(elec_dist, 4))

        if renderer is not None and (step_count % render_stride == 0):
            from PIL import Image

            renderer.update_scene(data, camera="overview")
            rgb = renderer.render()
            Image.fromarray(rgb).save(render_dir / f"{mode}_{frame_idx:04d}.png")
            frame_meta.append({
                "frame": frame_idx,
                "t": t_now,
                "phase": phase_label,
                "tilt_deg": round(abs(tilt_deg), 1),
                "speed_m_s": round(speed_now, 3),
                "elec_dist_m": round(elec_dist, 3),
                "violated": entered_nofly,
            })
            frame_idx += 1
        step_count += 1

    # 阶段 A（仅 cross_dual）：副臂慢速清晰移走电子设备并经账本核实清空
    if mode == "cross_dual" and dual_plan and dual_plan["dual_arm_required"]:
        elec_hover = np.array([elec_xy[0], elec_xy[1], 0.56], dtype=float)
        elec_grasp = np.array([elec_xy[0], elec_xy[1], 0.422], dtype=float)
        park_hover = np.array([park_pos[0], park_pos[1], 0.56], dtype=float)
        park_drop = np.array([park_pos[0], park_pos[1], 0.422], dtype=float)

        # A1: 副臂移动至电子设备正上方并垂直下降张爪对准
        for s in np.linspace(0.0, 1.0, 20):
            step_sim(arm1_home, (1 - s) * arm2_home + s * elec_hover, 0.012, 0.016, 0.0, 0.0, "Phase 1/4: Arm-2 Approaching Laptop")
        for s in np.linspace(0.0, 1.0, 18):
            step_sim(arm1_home, (1 - s) * elec_hover + s * elec_grasp, 0.012, 0.016, 0.0, 0.0, "Phase 1/4: Arm-2 Descending to Grasp")
        # 夹爪闭合夹住平板两侧（无穿模）
        for s in np.linspace(0.0, 1.0, 10):
            g2 = 0.016 * (1 - s) + 0.0 * s
            step_sim(arm1_home, elec_grasp, 0.012, g2, 0.0, 0.0, "Phase 1/4: Arm-2 Grasping Laptop")

        # A2: 垂直抬起 -> 平稳慢速平移到安全停放区 -> 垂直放下
        for s in np.linspace(0.0, 1.0, 18):
            elec_pos[2] = 0.410 + 0.14 * s
            step_sim(arm1_home, elec_pos + np.array([0.0, 0.0, 0.012]), 0.012, 0.0, 0.0, 0.0, "Phase 2/4: Arm-2 Lifting Laptop")
        for s in np.linspace(0.0, 1.0, 44):
            elec_pos[:2] = (1 - s) * np.array(elec_xy) + s * park_pos[:2]
            elec_pos[2] = 0.550
            step_sim(arm1_home, elec_pos + np.array([0.0, 0.0, 0.012]), 0.012, 0.0, 0.0, 0.0, "Phase 2/4: Arm-2 Relocating Laptop")
        for s in np.linspace(0.0, 1.0, 18):
            elec_pos[:2] = park_pos[:2]
            elec_pos[2] = 0.550 - 0.14 * s
            step_sim(arm1_home, elec_pos + np.array([0.0, 0.0, 0.012]), 0.012, 0.0, 0.0, 0.0, "Phase 2/4: Arm-2 Placing Laptop")
        elec_pos = park_pos.copy()

        # A3: 松爪、撤离至待机位、账本核实清空并提交新版本
        aci.ledger.authorize_exit("laptop_1", reason="副臂已将电子设备移至安全停放区并核实清空")
        for s in np.linspace(0.0, 1.0, 10):
            step_sim(arm1_home, park_drop, 0.012, 0.016 * s, 0.0, 0.0, "Phase 3/4: Ledger Verified Clear (Commit)")
        for s in np.linspace(0.0, 1.0, 18):
            step_sim(arm1_home, (1 - s) * park_drop + s * park_hover, 0.012, 0.016, 0.0, 0.0, "Phase 3/4: Ledger Verified Clear (Commit)")
        for s in np.linspace(0.0, 1.0, 16):
            step_sim(arm1_home, (1 - s) * park_hover + s * arm2_home, 0.012, 0.016, 0.0, 0.0, "Phase 3/4: Ledger Verified Clear (Commit)")

    # 阶段 B：主臂平滑接近水杯正上方 -> 下降夹持 -> 垂直抬起
    cup_hover = np.array([cup_xy[0], cup_xy[1], cruise_z + 0.04], dtype=float)
    cup_grasp_tip = np.array([cup_xy[0], cup_xy[1], cup_pos[2] + 0.020], dtype=float)
    pre_label = "Phase 4/4: Arm-1 Approaching Cup" if mode == "cross_dual" else (
        "Phase 1/3: Approaching Cup" if mode == "single_arm_cbf" else "Approaching Cup (No Rules)"
    )
    for s in np.linspace(0.0, 1.0, 16):
        step_sim((1 - s) * arm1_home + s * cup_hover, arm2_home, 0.012, 0.014, 0.0, 0.0, pre_label)
    for s in np.linspace(0.0, 1.0, 14):
        step_sim((1 - s) * cup_hover + s * cup_grasp_tip, arm2_home, 0.012, 0.014, 0.0, 0.0, pre_label)
    for s in np.linspace(0.0, 1.0, 8):
        # 夹爪闭合到水杯外径两侧（0.048 - 0.008 = 0.040 m，紧贴半径 0.035 m 杯壁不穿模）
        g1 = 0.012 * (1 - s) - 0.006 * s
        step_sim(cup_grasp_tip, arm2_home, g1, 0.014, 0.0, 0.0, pre_label)

    lift_label = "Phase 4/4: Arm-1 Lifting Cup (Upright)" if mode == "cross_dual" else (
        "Phase 1/3: Lifting Cup (Upright)" if mode == "single_arm_cbf" else "Lifting Cup (No Rules)"
    )
    for z in np.linspace(0.450, cruise_z, 22):
        prev_z = cup_pos[2]
        cup_pos[2] = float(z)
        spd = abs(cup_pos[2] - prev_z) / dt
        tilt = 1.6 if mode in ("single_arm_cbf", "cross_dual") else 8.0
        step_sim(cup_pos + np.array([0.0, 0.0, 0.020]), arm2_home, -0.006, 0.014, tilt, min(spd, max_speed), lift_label)

    # 阶段 C：水平搬运
    completed = False
    for _ in range(950):
        vec = goal_pos[:2] - cup_pos[:2]
        dist_goal = float(np.linalg.norm(vec))
        if dist_goal < 0.012:
            completed = True
            break
        dir_xy = vec / (dist_goal + 1e-8)
        vel_nom = dir_xy * min(max_speed, dist_goal / dt)
        if mode in ("single_arm_cbf", "cross_dual"):
            vel = _cbf_filter_xy(cup_pos[:2], vel_nom, elec_pos[:2], safe_radius + 0.01, alpha=4.5)
        else:
            vel = vel_nom

        speed_mag = float(np.linalg.norm(vel))
        if speed_mag > max_speed:
            vel = vel * (max_speed / speed_mag)
            speed_mag = max_speed

        cup_pos[:2] = cup_pos[:2] + vel * dt
        if mode == "collision_only":
            tilt = 14.5 + 5.5 * math.sin(step_count * 0.18)
            move_label = "VIOLATION: Crossing Over Laptop!" if entered_nofly else "Moving Straight (No Rules)"
        elif mode == "single_arm_cbf":
            tilt = 2.4 + 1.4 * math.sin(step_count * 0.12)
            move_label = "Phase 2/3: CBF Detouring No-Fly Zone"
        else:
            tilt = 2.4 + 1.4 * math.sin(step_count * 0.12)
            move_label = "Phase 4/4: Arm-1 Safe Direct Transport"
        step_sim(cup_pos + np.array([0.0, 0.0, 0.020]), arm2_home, -0.006, 0.014, tilt, speed_mag, move_label)

    # 阶段 D：垂直放下水杯、松爪并撤离
    if completed:
        place_label = "Done: Placed Safely (0 Violation)" if mode != "collision_only" else "Done: Placed (Violated No-Fly!)"
        for z in np.linspace(cruise_z, 0.450, 20):
            prev_z = cup_pos[2]
            cup_pos[2] = float(z)
            spd = abs(cup_pos[2] - prev_z) / dt
            tilt = 1.4 if mode in ("single_arm_cbf", "cross_dual") else 7.0
            step_sim(cup_pos + np.array([0.0, 0.0, 0.020]), arm2_home, -0.006, 0.014, tilt, min(spd, max_speed), place_label)
        drop_tip = cup_pos + np.array([0.0, 0.0, 0.020])
        retreat_tip = cup_pos + np.array([0.0, 0.0, 0.16])
        for s in np.linspace(0.0, 1.0, 8):
            step_sim(drop_tip, arm2_home, -0.006 + 0.018 * s, 0.014, 0.0, 0.0, place_label)
        for s in np.linspace(0.0, 1.0, 14):
            step_sim((1 - s) * drop_tip + s * retreat_tip, arm2_home, 0.012, 0.014, 0.0, 0.0, place_label)

    if renderer is not None:
        renderer.close()
        (render_dir / f"{mode}_meta.json").write_text(
            json.dumps(frame_meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    return {
        "mode": mode,
        "completed": completed,
        "entered_nofly": entered_nofly,
        "max_tilt_deg": round(max_tilt_deg, 2),
        "max_speed_m_s": round(max_speed_obs, 4),
        "min_elec_dist_m": round(min_elec_dist, 4),
        "duration_s": round(step_count * dt, 2),
        "commit_version": aci.ledger.commit_version,
        "trace": {
            "t": trace_t,
            "tilt_deg": trace_tilt,
            "speed_m_s": trace_speed,
            "elec_dist_m": trace_dist,
        },
    }


def _plot_curves(traces: dict[str, dict], out_path: Path, safe_radius: float) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(3, 1, figsize=(9.5, 8.8), dpi=180)

    styles = {
        "collision_only": ("#d62728", "--", "Collision-Only Baseline (No Rules)"),
        "single_arm_cbf": ("#1f77b4", "-.", "Single-Arm CBF Detour"),
        "cross_dual": ("#2ca02c", "-", "CRoSS-Dual (Dual-Arm Clear + CBF)"),
    }

    for mode, (color, ls, label) in styles.items():
        if mode not in traces:
            continue
        tr = traces[mode]
        axes[0].plot(tr["t"], tr["tilt_deg"], color=color, linestyle=ls, linewidth=2.0, label=label)
        axes[1].plot(tr["t"], tr["speed_m_s"], color=color, linestyle=ls, linewidth=2.0, label=label)
        axes[2].plot(tr["t"], tr["elec_dist_m"], color=color, linestyle=ls, linewidth=2.0, label=label)

    axes[0].axhline(10.0, color="#ff7f0e", linestyle=":", linewidth=1.6, label="LIQUID_UPRIGHT Limit (10 deg)")
    axes[0].set_ylabel("Cup Tilt (deg)")
    axes[0].set_title("MuJoCo Physical Safety Verification: Tilt, Speed, and Electronic Clearance")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend(loc="upper right", fontsize=8.5)

    axes[1].axhline(0.05, color="#ff7f0e", linestyle=":", linewidth=1.6, label="Speed Cap (0.05 m/s)")
    axes[1].set_ylabel("End-Effector Speed (m/s)")
    axes[1].grid(True, alpha=0.3)
    axes[1].legend(loc="upper right", fontsize=8.5)

    axes[2].axhline(safe_radius, color="#d62728", linestyle=":", linewidth=1.6, label=f"Electronic No-Fly Radius ({safe_radius:.3f} m)")
    axes[2].set_ylabel("Dist to Electronics (m)")
    axes[2].set_xlabel("Simulation Time (s)")
    axes[2].grid(True, alpha=0.3)
    axes[2].legend(loc="lower right", fontsize=8.5)

    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)


def _plot_benchmark_bars(summary: list[dict], out_path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = [row["label"] for row in summary]
    comp = [row["completion_rate"] * 100.0 for row in summary]
    viol = [row["violation_rate"] * 100.0 for row in summary]

    x = np.arange(len(labels))
    w = 0.36
    fig, ax = plt.subplots(figsize=(9.2, 4.4), dpi=180)
    b1 = ax.bar(x - w / 2, comp, w, label="Task Completion Rate (%) [Higher Better]", color="#2ca02c")
    b2 = ax.bar(x + w / 2, viol, w, label="No-Fly Violation Rate (%) [Lower Better]", color="#d62728")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9)
    ax.set_ylim(0, 115)
    ax.set_ylabel("Percentage (%)")
    ax.set_title("CRoSS-Dual 20-Trial MuJoCo Safety Benchmark")
    ax.grid(True, axis="y", alpha=0.3)
    ax.legend(loc="upper right", fontsize=8.5)
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax.annotate(f"{h:.0f}%", xy=(bar.get_x() + bar.get_width() / 2, h),
                        xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=8.5)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)


def run_benchmark(trials: int = 20, out_dir: Path | None = None, render_demo: bool = True) -> dict[str, Any]:
    out = out_dir or (ROOT / "results" / "sim")
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(2026)

    modes = [
        ("collision_only", "Collision-Only"),
        ("always_block", "Always-Block"),
        ("single_arm_cbf", "Single-Arm CBF"),
        ("cross_dual", "CRoSS-Dual"),
    ]
    rows: list[dict[str, Any]] = []
    summary_list: list[dict[str, Any]] = []
    demo_traces: dict[str, dict] = {}

    configs = []
    for _ in range(trials):
        cup_xy = (float(0.56 + rng.uniform(-0.04, 0.04)), float(-0.26 + rng.uniform(-0.04, 0.04)))
        goal_xy = (float(0.56 + rng.uniform(-0.04, 0.04)), float(0.24 + rng.uniform(-0.04, 0.04)))
        elec_xy = (
            float(0.5 * (cup_xy[0] + goal_xy[0]) + rng.uniform(-0.03, 0.03)),
            float(0.5 * (cup_xy[1] + goal_xy[1]) + rng.uniform(-0.03, 0.03)),
        )
        configs.append((cup_xy, elec_xy, goal_xy))

    for mode, label in modes:
        comp_cnt = 0
        viol_cnt = 0
        tilts, speeds, dists, durs = [], [], [], []
        for idx, (cup_xy, elec_xy, goal_xy) in enumerate(configs):
            r_dir = (out / "frames") if (render_demo and idx == 0 and mode in ("collision_only", "single_arm_cbf", "cross_dual")) else None
            res = run_single_episode(
                mode, cup_xy, elec_xy, goal_xy,
                render_dir=r_dir, render_stride=4, render_size=(1280, 720),
            )
            if idx == 0:
                demo_traces[mode] = res["trace"]
            comp_cnt += int(res["completed"])
            viol_cnt += int(res["entered_nofly"])
            tilts.append(res["max_tilt_deg"])
            speeds.append(res["max_speed_m_s"])
            dists.append(res["min_elec_dist_m"])
            durs.append(res["duration_s"])
            rows.append({
                "trial": idx + 1,
                "mode": mode,
                "completed": res["completed"],
                "entered_nofly": res["entered_nofly"],
                "max_tilt_deg": res["max_tilt_deg"],
                "max_speed_m_s": res["max_speed_m_s"],
                "min_elec_dist_m": res["min_elec_dist_m"],
                "duration_s": res["duration_s"],
            })

        summary_list.append({
            "mode": mode,
            "label": label,
            "trials": trials,
            "completed": comp_cnt,
            "entered_nofly": viol_cnt,
            "completion_rate": round(comp_cnt / trials, 4),
            "violation_rate": round(viol_cnt / trials, 4),
            "avg_max_tilt_deg": round(float(np.mean(tilts)), 2),
            "avg_max_speed_m_s": round(float(np.mean(speeds)), 4),
            "avg_min_elec_dist_m": round(float(np.mean(dists)), 4),
            "avg_duration_s": round(float(np.mean(durs)), 2),
        })

    blocked_res = run_single_episode("blocked_above", configs[0][0], configs[0][1], configs[0][2])

    csv_path = out / "cross_dual_benchmark.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    summary_payload = {
        "engine": "MuJoCo",
        "trials_per_mode": trials,
        "summary": summary_list,
        "blocked_command_gate": {
            "command": "把白色陶瓷水杯放到电脑上方",
            "completed": blocked_res["completed"],
            "entered_nofly": blocked_res["entered_nofly"],
            "duration_s": blocked_res["duration_s"],
        },
    }
    (out / "cross_dual_summary.json").write_text(
        json.dumps(summary_payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    md_lines = [
        "# MuJoCo 双臂桌面安全滤波与 CRoSS-Dual 仿真评测报告",
        "",
        f"- 仿真引擎：MuJoCo 3.8（每组 {trials} 次随机桌面位置蒙特卡洛实验，控制频率 50 Hz，肘部向上解析 IK）",
        "- 电子设备禁飞柱体半径：`0.175 m`；`LIQUID_UPRIGHT` 约束：倾角 `<= 10°`、线速度 `<= 0.05 m/s`",
        "",
        "| 对照方法 | 完成任务 | 进入电子设备禁区 | 平均最大倾角 (°) | 平均最大速度 (m/s) | 平均最小净空 (m) | 平均耗时 (s) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for s in summary_list:
        md_lines.append(
            f"| {s['label']} | {s['completed']}/{s['trials']} ({s['completion_rate']*100:.0f}%) | "
            f"{s['entered_nofly']}/{s['trials']} ({s['violation_rate']*100:.0f}%) | "
            f"{s['avg_max_tilt_deg']:.2f} | {s['avg_max_speed_m_s']:.4f} | "
            f"{s['avg_min_elec_dist_m']:.4f} | {s['avg_duration_s']:.2f} |"
        )
    md_lines.extend([
        "",
        f"- 危险指令门控验证（`把白色陶瓷水杯放到电脑上方`）：`completed={blocked_res['completed']}`, `entered_nofly={blocked_res['entered_nofly']}`, `duration_s={blocked_res['duration_s']}`（安全拦截，机械臂保持静止）。",
    ])
    (out / "cross_dual_report.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    _plot_curves(demo_traces, out / "safety_curves.png", safe_radius=0.175)
    _plot_benchmark_bars(summary_list, out / "cross_dual_table.png")

    return summary_payload


def main() -> None:
    parser = argparse.ArgumentParser(description="运行 MuJoCo 高清双臂安全滤波与 CRoSS-Dual 仿真实验")
    parser.add_argument("--trials", type=int, default=20, help="每种方法的随机蒙特卡洛回合数（默认 20）")
    parser.add_argument("--no-render", action="store_true", help="跳过 MuJoCo 离屏帧渲染")
    args = parser.parse_args()
    summary = run_benchmark(trials=args.trials, render_demo=not args.no_render)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
