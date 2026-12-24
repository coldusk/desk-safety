"""6 自由度阻尼最小二乘雅可比逆运动学（DLS-IK）与 6 阶段安全抓放执行器。"""
import math
import time

import mujoco
import numpy as np

from sim.camera import render_rgb_frame
from sim.planner_3d import plan_3d_astar, resample_path
from sim.safety_zones import SafetyConfig3D

# 机械臂安全初始待机位姿（收在桌面后上方，完全不遮挡 desk_cam 视野）
HOME_QPOS = np.array([0.0, -1.05, 1.95, 0.0, 0.70, 0.0], dtype=float)
# 末端竖直向下目标旋转矩阵（夹爪 Z 轴指向世界 -Z，确保水杯直立）
UPRIGHT_ROT = np.array([
    [1.0, 0.0, 0.0],
    [0.0, -1.0, 0.0],
    [0.0, 0.0, -1.0],
], dtype=float)


def _orientation_error(target_mat: np.ndarray, cur_mat: np.ndarray) -> np.ndarray:
    """计算旋转矩阵误差向量 ω = 0.5 * sum(c_i × t_i)（三维角速度误差）。"""
    return 0.5 * (
        np.cross(cur_mat[:, 0], target_mat[:, 0])
        + np.cross(cur_mat[:, 1], target_mat[:, 1])
        + np.cross(cur_mat[:, 2], target_mat[:, 2])
    )


def _tilt_deg_from_vertical(rot_mat: np.ndarray) -> float:
    """计算物体 Z 轴与世界竖直轴 +Z 的夹角（度）。"""
    cos_val = float(np.clip(rot_mat[2, 2], -1.0, 1.0))
    return math.degrees(math.acos(cos_val))


def solve_dls_ik(
    model: mujoco.MjModel,
    target_pos: np.ndarray,
    q_init: np.ndarray,
    *,
    target_rot: np.ndarray = UPRIGHT_ROT,
    damping: float = 0.05,
    max_iters: int = 80,
    pos_tol: float = 0.0025,
    rot_tol: float = 0.02,
) -> tuple[np.ndarray, float, float]:
    """阻尼最小二乘雅可比逆运动学（DLS-IK）：求解 6 轴关节角 q[0..5]。

    返回 (q_sol, pos_err_m, tilt_err_deg)。
    """
    ik_data = mujoco.MjData(model)
    ee_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, "ee_site")
    q = q_init.copy()

    j_limits = np.array([model.jnt_range[i] for i in range(6)], dtype=float)
    jacp = np.zeros((3, model.nv))
    jacr = np.zeros((3, model.nv))

    pos_err_norm = 1.0
    tilt_err_deg = 0.0

    for _ in range(max_iters):
        ik_data.qpos[:6] = q
        mujoco.mj_kinematics(model, ik_data)
        mujoco.mj_comPos(model, ik_data)

        cur_pos = ik_data.site_xpos[ee_id]
        cur_rot = ik_data.site_xmat[ee_id].reshape(3, 3)

        e_pos = target_pos - cur_pos
        # 仅约束夹爪 Z 轴竖直向下（5-DOF 指向 + 弱 yaw 正则），避免 6 轴腕部奇异
        z_cur = cur_rot[:, 2]
        z_des = target_rot[:, 2]
        e_rot = np.cross(z_cur, z_des)
        pos_err_norm = float(np.linalg.norm(e_pos))
        tilt_err_deg = math.degrees(math.acos(float(np.clip(np.dot(z_cur, z_des), -1.0, 1.0))))
        if pos_err_norm < pos_tol and math.radians(tilt_err_deg) < rot_tol:
            break

        mujoco.mj_jacSite(model, ik_data, jacp, jacr, ee_id)
        J = np.vstack([jacp[:, :6], 0.55 * jacr[:, :6]])
        err = np.concatenate([e_pos, 0.55 * e_rot])
        JJt = J @ J.T + (damping ** 2) * np.eye(6)
        dq = J.T @ np.linalg.solve(JJt, err)
        # 限制单步更新幅度保证数值平滑
        step_norm = float(np.linalg.norm(dq))
        if step_norm > 0.25:
            dq *= 0.25 / step_norm
        q = np.clip(q + dq, j_limits[:, 0], j_limits[:, 1])

    return q, pos_err_norm, tilt_err_deg


def set_arm_home(model: mujoco.MjModel, data: mujoco.MjData) -> None:
    data.qpos[:6] = HOME_QPOS
    data.qpos[6:8] = [0.0, 0.0]
    data.ctrl[:6] = HOME_QPOS
    data.ctrl[6:8] = [0.0, 0.0]
    mujoco.mj_forward(model, data)


def _body_freejoint_qpos_addr(model: mujoco.MjModel, sim_id: str) -> int:
    jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"fj_{sim_id}")
    if jid < 0:
        raise ValueError(f"找不到物体自由关节：fj_{sim_id}")
    return int(model.jnt_qposadr[jid])


def _body_freejoint_qvel_addr(model: mujoco.MjModel, sim_id: str) -> int:
    jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f"fj_{sim_id}")
    return int(model.jnt_dofadr[jid])


def execute_pick_and_place(
    model: mujoco.MjModel,
    data: mujoco.MjData,
    target_3d: dict,
    place_goal_3d: np.ndarray,
    safe_transport_path: list[np.ndarray],
    safety_cfg: SafetyConfig3D,
    objects_3d: dict[str, dict],
    *,
    action: str = "place",
    record_gif: bool = False,
    live_viewer: bool = False,
    loop_viewer: bool = False,
) -> dict:
    """执行 6 阶段安全抓放运动并采集关节角、倾角、电气安全距离与动画帧。

    在 live_viewer=True 模式下：
      - 仿真结束后窗口保持打开，不会自动关闭；
      - 按 [R] 键可随时复位并重新完整演示；
      - 按 [Space] 键可暂停/继续；关闭窗口退出。
    """
    ee_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, "ee_site")
    target_sim_id = target_3d["sim_id"]
    target_bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, f"obj_{target_sim_id}")
    qpos_adr = _body_freejoint_qpos_addr(model, target_sim_id)
    qvel_adr = _body_freejoint_qvel_addr(model, target_sim_id)

    tx, ty, tz = target_3d["pos_3d"]
    thz = target_3d["size"][2]
    grasp_z = max(0.035, tz + thz * (target_3d.get("grasp_ratio", 0.6) - 0.5))
    transport_z = float(safe_transport_path[0][2])

    pre_grasp = np.array([tx, ty, transport_z])
    grasp_pt = np.array([tx, ty, grasp_z])
    lift_pt = np.array([tx, ty, transport_z])

    # 根据安全限速设定单步插值步长（含液体时更平稳）
    step_dist = 0.008 if safety_cfg.max_speed_m_s <= 0.06 else 0.014
    # 按目标物体半宽动态计算轻贴合夹持行程（两指全开内距 2 * 0.049 = 9.8cm），避免穿模导致松爪弹飞
    finger_open_inner = 0.056 - 0.007
    target_half = min(float(target_3d["size"][0]), float(target_3d["size"][1]))
    squeeze = 0.0005 if safety_cfg.gentle_grasp else 0.0015
    grip_closed = float(np.clip(finger_open_inner - target_half - squeeze, 0.002, 0.044))

    # 1_approach 也使用 3D A* 避开红色禁行柱，杜绝从待机位飞向目标时斜穿电脑上方！
    ee_start = data.site_xpos[ee_id].copy()
    try:
        approach_waypoints = plan_3d_astar(ee_start, pre_grasp, safety_cfg.nofly_zones)
    except RuntimeError:
        approach_waypoints = [ee_start, pre_grasp]

    phases = [
        ("1_approach", resample_path(approach_waypoints, step_dist=0.014), 0.0, False),
        ("2_descend", resample_path([pre_grasp, grasp_pt], step_dist=0.008), 0.0, False),
        ("3_grasp", [grasp_pt] * 12, grip_closed, True),
        ("4_lift", resample_path([grasp_pt, lift_pt], step_dist=step_dist), grip_closed, True),
    ]
    if action == "place":
        transport_sampled = resample_path(safe_transport_path, step_dist=step_dist)
        place_above = transport_sampled[-1].copy()
        # 根据目标放置高度动态计算末端放置高度（兼容放在桌面或堆叠在纸盒顶面），微落差 1.5mm 确保平稳着陆
        place_ee_z = float(place_goal_3d[2]) - (tz - grasp_z) + 0.0015
        place_pt = np.array([place_goal_3d[0], place_goal_3d[1], place_ee_z])
        retreat_z = max(transport_z, place_ee_z + 0.12)
        retreat_pt = np.array([place_goal_3d[0], place_goal_3d[1], retreat_z])
        phases += [
            ("5_transport", transport_sampled, grip_closed, True),
            ("6_place_release", resample_path([place_above, place_pt], step_dist=step_dist) + [place_pt] * 10, grip_closed, True),
            # 先原地充分松开两指（14 步约 0.34s，张开至 9.8cm），再缓慢垂直上提退刀，杜绝带倒水杯
            ("6_open_retreat", [place_pt] * 14 + resample_path([place_pt, retreat_pt], step_dist=0.012), 0.0, False),
        ]

    # 预先通过 DLS-IK 将笛卡尔轨迹解算为 6 轴关节角序列
    q_cur = data.qpos[:6].copy()
    joint_waypoints = []
    max_ik_err_m = 0.0
    for phase_name, pts, grip_val, attach in phases:
        for pt in pts:
            q_sol, pos_err, _ = solve_dls_ik(model, pt, q_cur)
            max_ik_err_m = max(max_ik_err_m, pos_err)
            q_cur = q_sol
            joint_waypoints.append((phase_name, q_sol, grip_val, attach))

    elec_objs = [o for o in objects_3d.values() if o["sim_id"] in safety_cfg.electrical_sim_ids]

    # 保存初始完整状态快照，用于按键 [R] 随时重演
    init_qpos = data.qpos.copy()
    init_qvel = data.qvel.copy()
    init_ctrl = data.ctrl.copy()
    attach_offset = np.array([0.0, 0.0, tz - grasp_z], dtype=float)
    dt = float(model.opt.timestep)
    substeps = 6  # 每航点推进 24ms 物理仿真

    telemetry = {
        "time_s": [],
        "phase": [],
        "q_rad": [],
        "ee_pos": [],
        "cup_tilt_deg": [],
        "elec_clearance_m": [],
    }
    frames = []
    visual_nofly_violations = 0
    renderer = mujoco.Renderer(model, height=480, width=640) if record_gif else None

    state_flags = {"replay": False, "paused": False}

    def _on_key(keycode: int) -> None:
        # GLFW keycodes: 'R' = 82, Space = 32
        if keycode in (82, 114):
            state_flags["replay"] = True
            state_flags["paused"] = False
            print("[3D 交互] 收到 [R] 键指令，正在重新播放仿真...", flush=True)
        elif keycode == 32:
            state_flags["paused"] = not state_flags["paused"]
            print(f"[3D 交互] {'已暂停' if state_flags['paused'] else '继续播放'}", flush=True)

    viewer_ctx = None
    if live_viewer:
        from mujoco import viewer as mj_viewer
        print("[3D 交互控制] 鼠标左键旋转 / 右键平移 / 滚轮缩放 | 按 [R] 键重新播放 | 按 [Space] 暂停/继续 | 关闭窗口退出", flush=True)
        viewer_ctx = mj_viewer.launch_passive(model, data, key_callback=_on_key)

    def _run_once(collect_metrics: bool) -> None:
        nonlocal visual_nofly_violations
        data.qpos[:] = init_qpos
        data.qvel[:] = init_qvel
        data.ctrl[:] = init_ctrl
        mujoco.mj_forward(model, data)
        sim_t = 0.0

        for step_idx, (phase_name, q_des, grip_val, attach) in enumerate(joint_waypoints):
            if viewer_ctx is not None:
                if not viewer_ctx.is_running() or state_flags["replay"]:
                    return
                while state_flags["paused"] and viewer_ctx.is_running() and not state_flags["replay"]:
                    viewer_ctx.sync()
                    time.sleep(0.03)
                if not viewer_ctx.is_running() or state_flags["replay"]:
                    return

            data.ctrl[:6] = q_des
            data.ctrl[6:8] = [grip_val, grip_val]
            for _ in range(substeps):
                mujoco.mj_step(model, data)
                if attach:
                    ee_p = data.site_xpos[ee_id]
                    ee_r = data.site_xmat[ee_id].reshape(3, 3)
                    data.qpos[qpos_adr:qpos_adr + 3] = ee_p + attach_offset
                    z_axis = -ee_r[:, 2]
                    z_axis = z_axis / (np.linalg.norm(z_axis) + 1e-9)
                    x_axis = np.array([1.0, 0.0, 0.0])
                    y_axis = np.cross(z_axis, x_axis)
                    y_axis = y_axis / (np.linalg.norm(y_axis) + 1e-9)
                    x_axis = np.cross(y_axis, z_axis)
                    cup_rot = np.column_stack([x_axis, y_axis, z_axis])
                    quat = np.zeros(4)
                    mujoco.mju_mat2Quat(quat, cup_rot.flatten())
                    data.qpos[qpos_adr + 3:qpos_adr + 7] = quat
                    data.qvel[qvel_adr:qvel_adr + 6] = 0.0
                    mujoco.mj_forward(model, data)
                sim_t += dt

            if collect_metrics:
                ee_p = data.site_xpos[ee_id].copy()
                if any(z.contains_visual(ee_p) for z in safety_cfg.nofly_zones):
                    visual_nofly_violations += 1
                cup_rot_cur = data.xmat[target_bid].reshape(3, 3)
                tilt_deg = _tilt_deg_from_vertical(cup_rot_cur)
                elec_d = float("inf")
                for eo in elec_objs:
                    ex, ey, _ = eo["pos_3d"]
                    ehx, ehy, _ = eo["size"]
                    dx = max(abs(ee_p[0] - ex) - ehx, 0.0)
                    dy = max(abs(ee_p[1] - ey) - ehy, 0.0)
                    d_surf = -min(ehx - abs(ee_p[0] - ex), ehy - abs(ee_p[1] - ey)) if (dx == 0 and dy == 0) else math.hypot(dx, dy)
                    elec_d = min(elec_d, d_surf)

                telemetry["time_s"].append(round(sim_t, 3))
                telemetry["phase"].append(phase_name)
                telemetry["q_rad"].append([round(float(v), 4) for v in data.qpos[:6]])
                telemetry["ee_pos"].append([round(float(v), 4) for v in ee_p])
                telemetry["cup_tilt_deg"].append(round(tilt_deg, 2))
                telemetry["elec_clearance_m"].append(round(elec_d, 4) if math.isfinite(elec_d) else None)

                if renderer is not None and (step_idx % 3 == 0 or step_idx == len(joint_waypoints) - 1):
                    frames.append(render_rgb_frame(model, data, renderer, cam_name="overview_cam"))

            if viewer_ctx is not None and viewer_ctx.is_running():
                viewer_ctx.sync()
                time.sleep(0.015)

        for _ in range(30):
            mujoco.mj_step(model, data)
        if collect_metrics and renderer is not None:
            frames.append(render_rgb_frame(model, data, renderer, cam_name="overview_cam"))
        if viewer_ctx is not None and viewer_ctx.is_running():
            viewer_ctx.sync()

    try:
        # 首次执行：完整采集遥测与动画帧
        _run_once(collect_metrics=True)
        final_cup_pos = data.xpos[target_bid].copy()
        final_cup_tilt_deg = _tilt_deg_from_vertical(data.xmat[target_bid].reshape(3, 3))

        # 若开启实时窗口，保持窗口打开直到用户手动关闭；支持按 [R] 键无限次重演或 --loop 自动循环
        if viewer_ctx is not None:
            print("[3D 交互] 本轮演示完成！按 [R] 键可重新播放，直接关闭 3D 窗口即可退出。", flush=True)
            idle_start = time.time()
            while viewer_ctx.is_running():
                if state_flags["replay"] or (loop_viewer and (time.time() - idle_start) >= 2.0):
                    state_flags["replay"] = False
                    _run_once(collect_metrics=False)
                    idle_start = time.time()
                    if viewer_ctx.is_running() and not state_flags["replay"]:
                        print("[3D 交互] 重演完成！按 [R] 键可再次播放，关闭窗口退出。", flush=True)
                viewer_ctx.sync()
                time.sleep(0.03)
    finally:
        if renderer is not None:
            renderer.close()
        if viewer_ctx is not None:
            viewer_ctx.close()

    transport_tilts = [t for ph, t in zip(telemetry["phase"], telemetry["cup_tilt_deg"]) if ph in ("4_lift", "5_transport", "6_place_release")]
    all_tilts = list(telemetry["cup_tilt_deg"]) + [round(final_cup_tilt_deg, 2)]
    transport_clears = [d for ph, d in zip(telemetry["phase"], telemetry["elec_clearance_m"]) if ph == "5_transport" and d is not None]

    ros2_trajectory = {
        "header": {"frame_id": "robot_base", "generator": "desk-safety MuJoCo DLS-IK"},
        "joint_names": ["j1", "j2", "j3", "j4", "j5", "j6"],
        "points": [
            {"time_from_start_s": t, "positions": q, "phase": ph}
            for t, q, ph in zip(telemetry["time_s"], telemetry["q_rad"], telemetry["phase"])
        ],
    }

    return {
        "executed": True,
        "steps": len(joint_waypoints),
        "max_ik_error_mm": round(max_ik_err_m * 1000.0, 2),
        "max_transport_tilt_deg": round(max(transport_tilts), 2) if transport_tilts else 0.0,
        "max_all_phase_tilt_deg": round(max(all_tilts), 2) if all_tilts else 0.0,
        "final_target_tilt_deg": round(final_cup_tilt_deg, 2),
        "min_transport_elec_clearance_m": round(min(transport_clears), 4) if transport_clears else None,
        "all_phase_visual_nofly_violations": visual_nofly_violations,
        "final_target_pos_3d": [round(float(v), 4) for v in final_cup_pos],
        "goal_place_pos_3d": [round(float(v), 4) for v in place_goal_3d],
        "placement_error_m": round(float(np.linalg.norm(final_cup_pos[:2] - place_goal_3d[:2])), 4),
        "telemetry": telemetry,
        "ros2_trajectory": ros2_trajectory,
        "frames": frames,
    }
