"""ROS 2 节点 3：纯感知驱动路径规划 + Franka Panda 7-DOF DLS-IK 抓取控制器。

严格传感器隔离：
- **绝不加载任何桌面或物体模型！** 仅加载 Panda 机械臂自身运动学模型做雅可比 IK；
- 仅订阅 `/desk_safety/perception_json` 与 `/joint_states`；
- 规划避开电子设备禁飞柱的安全贝塞尔绕行轨迹（`/desk_safety/safe_path`）与朴素直线对比轨迹（`/desk_safety/naive_path`）；
- 状态机驱动真实物理抓放搬运，持续向 `/panda/joint_command` 发布关节目标与夹爪开合指令。
"""
from __future__ import annotations

import json
import math
from typing import Any

import mujoco
import numpy as np
import rclpy
from geometry_msgs.msg import PoseStamped
from nav_msgs.msg import Path
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import JointState
from std_msgs.msg import String

from desk_safety_ros import ensure_project_on_path

ROOT = ensure_project_on_path()
PANDA_ONLY_XML = ROOT / "sim" / "assets" / "franka_emika_panda" / "panda.xml"
HAND_TO_FINGERTIP_Z = 0.1029


def _plan_detour(start_xy, goal_xy, cruise_z, zones):
    naive = [
        [start_xy[0] + (goal_xy[0] - start_xy[0]) * (i / 40.0), start_xy[1] + (goal_xy[1] - start_xy[1]) * (i / 40.0), cruise_z]
        for i in range(41)
    ]
    if not zones:
        return naive, naive

    def _clear(px, py, pad=0.015):
        return all(math.hypot(px - z["center"][0], py - z["center"][1]) >= z["radius"] + pad for z in zones)

    if all(_clear(p[0], p[1], pad=0.025) for p in naive):
        return naive, naive

    # 沿禁飞柱前侧（-X）生成平滑圆弧绕行路径，保持 x >= 0.34 远离 Panda 基座奇异区
    z0 = zones[0]
    cx, cy = float(z0["center"][0]), float(z0["center"][1])
    front_x = max(0.34, cx - float(z0["radius"]) - 0.015)
    knots = [
        np.array([start_xy[0], start_xy[1], cruise_z]),
        np.array([front_x, start_xy[1] * 0.72, cruise_z]),
        np.array([front_x, cy, cruise_z]),
        np.array([front_x, goal_xy[1] * 0.72, cruise_z]),
        np.array([goal_xy[0], goal_xy[1], cruise_z]),
    ]
    safe = []
    for k in range(len(knots) - 1):
        for j in range(15):
            t = j / 15.0
            p = knots[k] * (1.0 - t) + knots[k + 1] * t
            safe.append([float(p[0]), float(p[1]), float(p[2])])
    safe.append([float(knots[-1][0]), float(knots[-1][1]), float(knots[-1][2])])
    return safe, naive


class MotionPlannerNode(Node):
    def __init__(self) -> None:
        super().__init__("motion_planner_node")
        # 仅加载机械臂自身运动学模型，不含任何桌面或物体
        self.ik_model = mujoco.MjModel.from_xml_path(str(PANDA_ONLY_XML))
        self.ik_data = mujoco.MjData(self.ik_model)
        self.hand_id = mujoco.mj_name2id(self.ik_model, mujoco.mjtObj.mjOBJ_BODY, "hand")

        self.latest_qpos: np.ndarray | None = None
        self._js_fresh = False
        self.perception: dict[str, Any] | None = None
        self.safe_path: list[list[float]] = []
        self.naive_path: list[list[float]] = []
        self.waypoints: list[tuple[np.ndarray, float, float, int]] = []  # (xyz, yaw_rad, grip_ctrl, hold_ticks)
        self.wp_idx = 0
        self.wp_tick = 0
        self.phase = "IDLE"

        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.pub_cmd = self.create_publisher(JointState, "/panda/joint_command", 10)
        self.pub_safe = self.create_publisher(Path, "/desk_safety/safe_path", latched)
        self.pub_naive = self.create_publisher(Path, "/desk_safety/naive_path", latched)
        self.pub_status = self.create_publisher(String, "/desk_safety/status", latched)

        self.create_subscription(JointState, "/joint_states", self._on_js, 10)
        self.create_subscription(String, "/desk_safety/perception_json", self._on_perception, latched)

        self.timer = self.create_timer(0.02, self._control_tick)
        self.get_logger().info("运动规划与 50Hz 7-DOF DLS-IK 控制节点已启动")

    def _on_js(self, msg: JointState) -> None:
        if len(msg.position) >= 9:
            self.latest_qpos = np.array(msg.position[:9], dtype=np.float64)
            self._js_fresh = True

    def _publish_path(self, pub, pts: list[list[float]]) -> None:
        msg = Path()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id = "world"
        for p in pts:
            ps = PoseStamped()
            ps.header = msg.header
            ps.pose.position.x, ps.pose.position.y, ps.pose.position.z = float(p[0]), float(p[1]), float(p[2])
            ps.pose.orientation.w = 1.0
            msg.poses.append(ps)
        pub.publish(msg)

    def _set_status(self, text: str) -> None:
        if text != self.phase:
            self.phase = text
            m = String()
            m.data = text
            self.pub_status.publish(m)
            self.get_logger().info(f"状态切换 -> {text}")

    def _on_perception(self, msg: String) -> None:
        p = json.loads(msg.data)
        self.perception = p
        s_xyz = p.get("start_xyz")
        g_xyz = p.get("goal_xyz")
        if not s_xyz or not g_xyz:
            self._set_status("WAIT_PERCEPTION")
            return

        cruise_z = float(p["cruise_z_m"])
        zones = p.get("nofly_zones", [])
        self.safe_path, self.naive_path = _plan_detour(s_xyz[:2], g_xyz[:2], cruise_z, zones)
        self._publish_path(self.pub_safe, self.safe_path)
        self._publish_path(self.pub_naive, self.naive_path)

        if p.get("status") != "ready_for_review":
            self.waypoints = []
            self._set_status(f"HOLD_{p.get('status', 'UNKNOWN').upper()}")
            return

        yaw = math.radians(float(p.get("grasp_yaw_deg", 0.0)))
        pre = np.array([s_xyz[0], s_xyz[1], cruise_z + 0.02])
        grasp = np.array([s_xyz[0], s_xyz[1], s_xyz[2]])
        above_g = np.array([g_xyz[0], g_xyz[1], cruise_z + 0.02])
        place = np.array([g_xyz[0], g_xyz[1], g_xyz[2]])

        # 50Hz 连续柔和插值轨迹（延长闭合保压并降低提拉/横移加速度，防止圆柱水杯中途滑落）
        # (target_tip_xyz, yaw_rad, grip_ctrl, max_dq, err_tol_m_or_None)
        wps: list[tuple[np.ndarray, float, float, float, float | None]] = []
        for _ in range(120):
            wps.append((pre, yaw, 255.0, 0.07, 0.008))
        for i in range(1, 61):
            t = i / 60.0
            wps.append((pre * (1 - t) + grasp * t, yaw, 255.0, 0.045, None))
        for _ in range(25):
            wps.append((grasp, yaw, 255.0, 0.035, None))
        # 充分闭合保压（70 步 ≈ 1.4 s），确保两指完全贴合并消除微滑
        for _ in range(70):
            wps.append((grasp, yaw, 0.0, 0.025, None))
        # 低加速度垂直平稳提拉（80 步）
        for i in range(1, 81):
            t = i / 80.0
            wps.append((grasp * (1 - t) + pre * t, yaw, 0.0, 0.030, None))
        # 连续平滑沿 safe_path 搬运（260 步，低侧向加速度防晃落）
        n_sp = len(self.safe_path)
        for i in range(1, 261):
            s = i / 260.0
            fi = s * (n_sp - 1)
            i0 = min(n_sp - 2, int(fi))
            lt = fi - i0
            p0 = np.array(self.safe_path[i0])
            p1 = np.array(self.safe_path[i0 + 1])
            pt = p0 * (1.0 - lt) + p1 * lt
            wps.append((np.array([pt[0], pt[1], cruise_z + 0.02]), yaw, 0.0, 0.035, None))
        for _ in range(35):
            wps.append((above_g, yaw, 0.0, 0.030, None))
        for i in range(1, 76):
            t = i / 75.0
            wps.append((above_g * (1 - t) + place * t, yaw, 0.0, 0.030, None))
        for _ in range(35):
            wps.append((place, yaw, 0.0, 0.025, None))
        for _ in range(35):
            wps.append((place, yaw, 255.0, 0.035, None))
        for i in range(1, 36):
            t = i / 35.0
            wps.append((place * (1 - t) + above_g * t, yaw, 255.0, 0.055, None))

        self.waypoints = wps
        self.wp_idx = 0
        self.wp_tick = 0
        self._set_status("EXECUTING")

    def _solve_ik(self, target_tip: np.ndarray, yaw_rad: float, max_dq: float = 0.06) -> tuple[np.ndarray, float]:
        self.ik_data.qpos[:9] = self.latest_qpos
        mujoco.mj_forward(self.ik_model, self.ik_data)

        mat = self.ik_data.xmat[self.hand_id].reshape(3, 3)
        cur_tip = self.ik_data.xpos[self.hand_id] + mat[:, 2] * HAND_TO_FINGERTIP_Z

        c, s = math.cos(yaw_rad), math.sin(yaw_rad)
        target_mat = np.array([[c, -s, 0.0], [-s, -c, 0.0], [0.0, 0.0, -1.0]])
        ori_err = 0.5 * (
            np.cross(mat[:, 0], target_mat[:, 0])
            + np.cross(mat[:, 1], target_mat[:, 1])
            + np.cross(mat[:, 2], target_mat[:, 2])
        )
        pos_err = target_tip - cur_tip
        ori_w = 0.55
        err = np.concatenate([pos_err, ori_w * ori_err])

        jacp = np.zeros((3, self.ik_model.nv))
        jacr = np.zeros((3, self.ik_model.nv))
        mujoco.mj_jac(self.ik_model, self.ik_data, jacp, jacr, cur_tip, self.hand_id)
        J = np.vstack([jacp[:, :7], ori_w * jacr[:, :7]])
        dq = J.T @ np.linalg.solve(J @ J.T + (0.06 ** 2) * np.eye(6), err)
        dq = np.clip(dq, -max_dq, max_dq)

        cmd = np.empty(7, dtype=np.float64)
        for j in range(7):
            lo, hi = self.ik_model.jnt_range[j]
            cmd[j] = float(np.clip(self.latest_qpos[j] + dq[j], lo, hi))
        return cmd, float(np.linalg.norm(pos_err))

    def _control_tick(self) -> None:
        if self.latest_qpos is None or not self.waypoints or not self._js_fresh:
            return
        self._js_fresh = False
        if self.wp_idx >= len(self.waypoints):
            self._set_status("DONE")
            return
        tgt, yaw, grip, max_dq, early_tol = self.waypoints[self.wp_idx]
        q_cmd, pos_err = self._solve_ik(tgt, yaw, max_dq=max_dq)

        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.name = [f"panda_joint{i}" for i in range(1, 8)] + ["panda_gripper"]
        msg.position = [float(v) for v in q_cmd] + [float(grip)]
        self.pub_cmd.publish(msg)

        if early_tol is not None and pos_err < early_tol:
            # 跳过剩余悬停等待，直接进入下降阶段
            while self.wp_idx < len(self.waypoints) and self.waypoints[self.wp_idx][4] is not None:
                self.wp_idx += 1
            return

        self.wp_idx += 1
        if self.wp_idx % 80 == 0:
            self.get_logger().info(f"进度 {self.wp_idx}/{len(self.waypoints)} (pos_err={pos_err*1000:.1f}mm)")


def main(args=None) -> None:
    rclpy.init(args=args)
    node = MotionPlannerNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
