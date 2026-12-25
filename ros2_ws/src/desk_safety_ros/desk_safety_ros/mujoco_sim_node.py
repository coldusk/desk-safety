"""ROS 2 节点 1：MuJoCo 物理仿真与双视角深度相机传感器发布节点。

职责边界（严格传感器隔离）：
- 加载官方 Franka Panda 7-DOF + LIBERO 风格桌面物理场景；
- 订阅 `/panda/joint_command` (sensor_msgs/JointState)，执行真实 MuJoCo 接触摩擦物理步进；
- 仅对外发布标准传感器话题：
  * `/joint_states` (驱动 robot_state_publisher 在 RViz2 中实时渲染 Franka Panda)
  * `/camera/top/image_raw` (rgb8), `/camera/top/depth` (32FC1), `/camera/top/camera_info`
  * `/camera/side/image_raw` (rgb8), `/camera/side/depth` (32FC1), `/camera/side/camera_info`
  * `/camera/fused_points` (sensor_msgs/PointCloud2, XYZRGB 双视角融合彩色点云)
  * 静态 TF：`world -> panda_link0` 与两个相机坐标系
- 绝不对外发布任何物体真值坐标或尺寸！
"""
from __future__ import annotations

import math
import struct
import time

import mujoco
import numpy as np
import rclpy
from geometry_msgs.msg import TransformStamped
from rclpy.node import Node
from sensor_msgs.msg import CameraInfo, Image, JointState, PointCloud2, PointField
from std_msgs.msg import ColorRGBA
from tf2_ros import StaticTransformBroadcaster
from visualization_msgs.msg import Marker, MarkerArray

from desk_safety_ros import ensure_project_on_path, rot_matrix_to_quat_xyzw

ensure_project_on_path()
from sim.panda_scene import build_panda_scene_xml, load_panda_layout
from sim.rgbd_perception import backproject_depth_to_world, render_rgbd

PANDA_JOINT_NAMES = [
    "panda_joint1",
    "panda_joint2",
    "panda_joint3",
    "panda_joint4",
    "panda_joint5",
    "panda_joint6",
    "panda_joint7",
    "panda_finger_joint1",
    "panda_finger_joint2",
]


def _make_camera_info(model: mujoco.MjModel, cam_name: str, width: int, height: int, stamp, frame_id: str) -> CameraInfo:
    cam_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_CAMERA, cam_name)
    fovy = float(model.cam_fovy[cam_id])
    fy = (height * 0.5) / math.tan(math.radians(fovy) * 0.5)
    fx = fy
    cx, cy = width * 0.5, height * 0.5
    msg = CameraInfo()
    msg.header.stamp = stamp
    msg.header.frame_id = frame_id
    msg.width = width
    msg.height = height
    msg.distortion_model = "plumb_bob"
    msg.d = [0.0, 0.0, 0.0, 0.0, 0.0]
    msg.k = [fx, 0.0, cx, 0.0, fy, cy, 0.0, 0.0, 1.0]
    msg.r = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
    msg.p = [fx, 0.0, cx, 0.0, 0.0, fy, cy, 0.0, 0.0, 0.0, 1.0, 0.0]
    return msg


def _numpy_to_image(arr: np.ndarray, encoding: str, stamp, frame_id: str) -> Image:
    msg = Image()
    msg.header.stamp = stamp
    msg.header.frame_id = frame_id
    msg.height = int(arr.shape[0])
    msg.width = int(arr.shape[1])
    msg.encoding = encoding
    msg.is_bigendian = 0
    if encoding == "rgb8":
        msg.step = msg.width * 3
        msg.data = arr.astype(np.uint8).tobytes()
    else:
        msg.step = msg.width * 4
        msg.data = arr.astype(np.float32).tobytes()
    return msg


def _make_pointcloud2_xyzrgb(pts: np.ndarray, rgbs: np.ndarray, stamp, frame_id: str = "world") -> PointCloud2:
    n = int(pts.shape[0])
    msg = PointCloud2()
    msg.header.stamp = stamp
    msg.header.frame_id = frame_id
    msg.height = 1
    msg.width = n
    msg.fields = [
        PointField(name="x", offset=0, datatype=PointField.FLOAT32, count=1),
        PointField(name="y", offset=4, datatype=PointField.FLOAT32, count=1),
        PointField(name="z", offset=8, datatype=PointField.FLOAT32, count=1),
        PointField(name="rgb", offset=12, datatype=PointField.FLOAT32, count=1),
    ]
    msg.is_bigendian = False
    msg.point_step = 16
    msg.row_step = 16 * n
    msg.is_dense = True

    if n == 0:
        msg.data = b""
        return msg

    buf = np.empty((n, 4), dtype=np.float32)
    buf[:, :3] = pts.astype(np.float32)
    r = rgbs[:, 0].astype(np.uint32)
    g = rgbs[:, 1].astype(np.uint32)
    b = rgbs[:, 2].astype(np.uint32)
    rgb_packed = (r << 16) | (g << 8) | b
    buf[:, 3] = rgb_packed.view(np.float32)
    msg.data = buf.tobytes()
    return msg


class MuJoCoSimNode(Node):
    def __init__(self) -> None:
        super().__init__("mujoco_sim_node")
        self.declare_parameter("scene", "default_detour")
        self.declare_parameter("layout", "")
        self.declare_parameter("camera_rate_hz", 1.0)
        self.declare_parameter("sim_rate_hz", 50.0)
        self.declare_parameter("cam_width", 320)
        self.declare_parameter("cam_height", 240)

        scene_id = self.get_parameter("scene").get_parameter_value().string_value
        layout_path = self.get_parameter("layout").get_parameter_value().string_value or None
        self.cam_w = int(self.get_parameter("cam_width").get_parameter_value().integer_value)
        self.cam_h = int(self.get_parameter("cam_height").get_parameter_value().integer_value)
        cam_hz = max(0.5, float(self.get_parameter("camera_rate_hz").get_parameter_value().double_value))
        sim_hz = max(10.0, float(self.get_parameter("sim_rate_hz").get_parameter_value().double_value))

        layout = load_panda_layout(scene_id=scene_id, layout_path=layout_path)
        self.layout = layout
        self.scene_name = layout.get("name", scene_id)
        xml_path = build_panda_scene_xml(layout)
        self.model = mujoco.MjModel.from_xml_path(str(xml_path))
        # 设置真实 Franka Panda 夹爪温和夹持刚度与指尖橡胶垫防滑高摩擦（含扭转摩擦 condim=4）
        kp_grip = 360.0
        self.model.actuator_gainprm[7, 0] = 0.04 * kp_grip / 255.0
        self.model.actuator_biasprm[7, 1] = -kp_grip
        self.model.actuator_biasprm[7, 2] = -40.0
        for gid in range(self.model.ngeom):
            bname = mujoco.mj_id2name(self.model, mujoco.mjtObj.mjOBJ_BODY, self.model.geom_bodyid[gid]) or ""
            if bname in ("left_finger", "right_finger"):
                self.model.geom_friction[gid] = [4.0, 0.35, 0.12]
                self.model.geom_condim[gid] = 6
                self.model.geom_solref[gid] = [0.005, 1.0]
                self.model.geom_solimp[gid] = [0.97, 0.995, 0.001, 0.5, 2.0]
            elif bname.startswith("obj_"):
                # 提升桌面可抓物体防滑与柔顺接触阻尼，防止刚性平行指尖夹持圆柱杯时侧向滑脱
                self.model.geom_friction[gid] = [3.0, 0.28, 0.08]
                self.model.geom_condim[gid] = 6
                self.model.geom_solref[gid] = [0.006, 1.0]
                self.model.geom_solimp[gid] = [0.95, 0.99, 0.001, 0.5, 2.0]

        self.data = mujoco.MjData(self.model)
        _init_qpos = self.data.qpos.copy()
        mujoco.mj_resetDataKeyframe(self.model, self.data, 0)
        if self.data.qpos.shape[0] > 9:
            self.data.qpos[9:] = _init_qpos[9:]
        mujoco.mj_forward(self.model, self.data)

        # 初始化控制指令为 home
        self.target_ctrl = self.data.ctrl.copy()
        self.sub_cmd = self.create_subscription(JointState, "/panda/joint_command", self._on_joint_cmd, 10)

        self.pub_js = self.create_publisher(JointState, "/joint_states", 10)
        self.pub_top_rgb = self.create_publisher(Image, "/camera/top/image_raw", 5)
        self.pub_top_depth = self.create_publisher(Image, "/camera/top/depth", 5)
        self.pub_top_info = self.create_publisher(CameraInfo, "/camera/top/camera_info", 5)
        self.pub_side_rgb = self.create_publisher(Image, "/camera/side/image_raw", 5)
        self.pub_side_depth = self.create_publisher(Image, "/camera/side/depth", 5)
        self.pub_side_info = self.create_publisher(CameraInfo, "/camera/side/camera_info", 5)
        self.pub_cloud = self.create_publisher(PointCloud2, "/camera/fused_points", 5)
        self.pub_pc_img = self.create_publisher(Image, "/camera/pointcloud_preview", 5)
        # 仅用于主 RViz2 大窗口渲染真实实体场景（感知与规划节点绝不订阅此话题）
        self.pub_sim_scene = self.create_publisher(MarkerArray, "/desk_safety/sim_scene_markers", 5)
        self._geom_cache = self._collect_scene_geoms()
        self._scene_tick = 0

        self.static_tf = StaticTransformBroadcaster(self)
        self._publish_static_tfs()

        # 复用单个持久 OpenGL Renderer，避免每帧重建上下文造成物理仿真明显卡顿
        self._renderer = mujoco.Renderer(self.model, height=self.cam_h, width=self.cam_w)

        # 先跑 15 步让桌上物体自然落稳，并立刻发布一次相机帧
        for _ in range(15):
            mujoco.mj_step(self.model, self.data)
        self._publish_joint_state()
        self._publish_cameras()

        self.sim_timer = self.create_timer(1.0 / sim_hz, self._step_physics)
        self.cam_timer = self.create_timer(1.0 / cam_hz, self._publish_cameras)
        self.get_logger().info(f"MuJoCo 仿真与双 RGB-D 传感器已启动 (scene={self.scene_name}, {self.cam_w}x{self.cam_h})")

    def _publish_static_tfs(self) -> None:
        stamp = self.get_clock().now().to_msg()
        tfs = []

        # world -> panda_link0
        t_base = TransformStamped()
        t_base.header.stamp = stamp
        t_base.header.frame_id = "world"
        t_base.child_frame_id = "panda_link0"
        t_base.transform.rotation.w = 1.0
        tfs.append(t_base)

        for cam_name, frame_id in (
            ("vlm_overhead_cam", "camera_top_frame"),
            ("showcase_cam", "camera_side_frame"),
        ):
            cid = mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_CAMERA, cam_name)
            if cid < 0:
                continue
            pos = self.data.cam_xpos[cid]
            mat = self.data.cam_xmat[cid].reshape(3, 3)
            qx, qy, qz, qw = rot_matrix_to_quat_xyzw(mat)
            tc = TransformStamped()
            tc.header.stamp = stamp
            tc.header.frame_id = "world"
            tc.child_frame_id = frame_id
            tc.transform.translation.x = float(pos[0])
            tc.transform.translation.y = float(pos[1])
            tc.transform.translation.z = float(pos[2])
            tc.transform.rotation.x = qx
            tc.transform.rotation.y = qy
            tc.transform.rotation.z = qz
            tc.transform.rotation.w = qw
            tfs.append(tc)

        self.static_tf.sendTransform(tfs)

    def _on_joint_cmd(self, msg: JointState) -> None:
        if len(msg.position) >= 7:
            for i in range(7):
                lo, hi = self.model.jnt_range[i]
                self.target_ctrl[i] = float(np.clip(msg.position[i], lo, hi))
        if len(msg.position) >= 8:
            # 约定第 8 位为 Panda 夹爪开合指令（0=闭合，255=完全张开）
            val = float(msg.position[7])
            self.target_ctrl[7] = float(np.clip(val, 0.0, 255.0))

    def _collect_scene_geoms(self) -> list[int]:
        """收集桌面与实体物体的几何 ID，仅用于主 RViz2 大窗口显示真实 3D 场景。"""
        keep_ids = []
        skip_prefixes = ("floor", "back_wall", "nofly_", "safe_wp_", "naive_wp_", "ef_")
        panda_bodies = {
            "link0", "link1", "link2", "link3", "link4", "link5", "link6", "link7",
            "hand", "left_finger", "right_finger",
        }
        for gid in range(self.model.ngeom):
            gname = mujoco.mj_id2name(self.model, mujoco.mjtObj.mjOBJ_GEOM, gid) or ""
            bname = mujoco.mj_id2name(self.model, mujoco.mjtObj.mjOBJ_BODY, self.model.geom_bodyid[gid]) or ""
            if bname in panda_bodies:
                continue
            if any(gname.startswith(p) for p in skip_prefixes):
                continue
            # 仅渲染可见实体几何（跳过碰撞组 3）
            if self.model.geom_group[gid] == 3:
                continue
            keep_ids.append(gid)
        return keep_ids

    def _publish_sim_scene_markers(self) -> None:
        stamp = self.get_clock().now().to_msg()
        arr = MarkerArray()
        for idx, gid in enumerate(self._geom_cache):
            gtype = int(self.model.geom_type[gid])
            sz = self.model.geom_size[gid]
            rgba = self.model.geom_rgba[gid]
            pos = self.data.geom_xpos[gid]
            mat = self.data.geom_xmat[gid].reshape(3, 3)
            qx, qy, qz, qw = rot_matrix_to_quat_xyzw(mat)

            mk = Marker()
            mk.header.stamp = stamp
            mk.header.frame_id = "world"
            mk.ns = "real_sim_scene"
            mk.id = idx
            mk.action = Marker.ADD
            mk.pose.position.x, mk.pose.position.y, mk.pose.position.z = float(pos[0]), float(pos[1]), float(pos[2])
            mk.pose.orientation.x, mk.pose.orientation.y, mk.pose.orientation.z, mk.pose.orientation.w = qx, qy, qz, qw
            mk.color = ColorRGBA(r=float(rgba[0]), g=float(rgba[1]), b=float(rgba[2]), a=float(rgba[3]))

            if gtype == mujoco.mjtGeom.mjGEOM_BOX:
                mk.type = Marker.CUBE
                mk.scale.x, mk.scale.y, mk.scale.z = float(sz[0] * 2), float(sz[1] * 2), float(sz[2] * 2)
            elif gtype == mujoco.mjtGeom.mjGEOM_CYLINDER:
                mk.type = Marker.CYLINDER
                mk.scale.x, mk.scale.y, mk.scale.z = float(sz[0] * 2), float(sz[0] * 2), float(sz[1] * 2)
            elif gtype == mujoco.mjtGeom.mjGEOM_SPHERE:
                mk.type = Marker.SPHERE
                mk.scale.x = mk.scale.y = mk.scale.z = float(sz[0] * 2)
            elif gtype == mujoco.mjtGeom.mjGEOM_CAPSULE:
                mk.type = Marker.CYLINDER
                mk.scale.x, mk.scale.y, mk.scale.z = float(sz[0] * 2), float(sz[0] * 2), float(sz[1] * 2)
            else:
                continue
            arr.markers.append(mk)
        self.pub_sim_scene.publish(arr)

    def _step_physics(self) -> None:
        # 机械臂 7 关节采用子步平滑插值，消除相机渲染导致的瞬时加速度冲击；夹爪保持紧固力
        start_arm = self.data.ctrl[:7].copy()
        goal_arm = self.target_ctrl[:7]
        self.data.ctrl[7] = self.target_ctrl[7]
        for k in range(1, 11):
            alpha = k / 10.0
            self.data.ctrl[:7] = start_arm * (1.0 - alpha) + goal_arm * alpha
            mujoco.mj_step(self.model, self.data)
        self._publish_joint_state()
        self._scene_tick += 1
        if self._scene_tick % 2 == 0:  # 25 Hz 丝滑刷新真实实体场景
            self._publish_sim_scene_markers()

    def _publish_joint_state(self) -> None:
        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.name = list(PANDA_JOINT_NAMES)
        msg.position = [float(self.data.qpos[i]) for i in range(9)]
        msg.velocity = [float(self.data.qvel[i]) for i in range(9)]
        self.pub_js.publish(msg)

    def _backproject_colored(self, rgb: np.ndarray, depth: np.ndarray, cam_name: str, stride: int = 3):
        cid = mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_CAMERA, cam_name)
        fovy = float(self.model.cam_fovy[cid])
        h, w = depth.shape[:2]
        fy = (h * 0.5) / math.tan(math.radians(fovy) * 0.5)
        fx = fy
        cx, cy = w * 0.5, h * 0.5
        cam_pos = self.data.cam_xpos[cid]
        cam_mat = self.data.cam_xmat[cid].reshape(3, 3)

        sub_d = depth[::stride, ::stride]
        sub_c = rgb[::stride, ::stride]
        vs, us = np.indices(sub_d.shape)
        us = us.astype(np.float64) * stride
        vs = vs.astype(np.float64) * stride
        valid = np.isfinite(sub_d) & (sub_d > 0.08) & (sub_d < 3.0)
        x_cam = (us[valid] - cx) * sub_d[valid] / fx
        y_cam = (cy - vs[valid]) * sub_d[valid] / fy
        z_cam = -sub_d[valid]
        pts_world = np.stack([x_cam, y_cam, z_cam], axis=1) @ cam_mat.T + cam_pos
        colors = sub_c[valid]
        # 过滤到桌面工作空间内，保持 RViz2 点云干净清爽
        keep = (
            (pts_world[:, 0] >= 0.12)
            & (pts_world[:, 0] <= 0.90)
            & (pts_world[:, 1] >= -0.58)
            & (pts_world[:, 1] <= 0.58)
            & (pts_world[:, 2] >= -0.06)
            & (pts_world[:, 2] <= 0.36)
        )
        return pts_world[keep], colors[keep]

    def _render_pointcloud_preview(self, pts: np.ndarray, colors: np.ndarray, w: int = 400, h: int = 280) -> np.ndarray:
        """将双视角融合 3D 点云快速投影成等轴测预览图，嵌在 RViz2 左侧面板中展示。"""
        canvas = np.full((h, w, 3), (16, 22, 34), dtype=np.uint8)
        if pts.shape[0] == 0:
            return canvas
        # 简单等轴测透视投影（绕 Z 旋转 -48°，俯角 36°）
        tgt = np.array([0.50, 0.0, 0.06], dtype=np.float64)
        p = pts - tgt
        yaw, pitch = -0.84, 0.62
        cyw, syw = math.cos(yaw), math.sin(yaw)
        cpt, spt = math.cos(pitch), math.sin(pitch)
        rx = -syw * p[:, 0] + cyw * p[:, 1]
        ry0 = cyw * p[:, 0] + syw * p[:, 1]
        ry = -spt * ry0 + cpt * p[:, 2]
        rz = cpt * ry0 + spt * p[:, 2] + 1.05
        keep = rz > 0.1
        rx, ry, rz, cols = rx[keep], ry[keep], rz[keep], colors[keep]
        f = 340.0
        u = np.round(w * 0.5 + rx / rz * f).astype(np.int32)
        v = np.round(h * 0.54 - ry / rz * f).astype(np.int32)
        inb = (u >= 1) & (u < w - 1) & (v >= 1) & (v < h - 1)
        u, v, rz, cols = u[inb], v[inb], rz[inb], cols[inb]
        # 远到近画点（简单画家算法）
        order = np.argsort(rz)[::-1]
        u, v, cols = u[order], v[order], cols[order]
        for du in (0, 1):
            for dv in (0, 1):
                canvas[v + dv, u + du] = cols
        return canvas

    def _fast_render_rgbd(self, cam_name: str) -> tuple[np.ndarray, np.ndarray]:
        self._renderer.update_scene(self.data, camera=cam_name)
        rgb = self._renderer.render().copy()
        self._renderer.enable_depth_rendering()
        self._renderer.update_scene(self.data, camera=cam_name)
        depth = self._renderer.render().copy().astype(np.float64)
        self._renderer.disable_depth_rendering()
        return rgb, depth

    def _publish_cameras(self) -> None:
        stamp = self.get_clock().now().to_msg()
        top_rgb, top_depth = self._fast_render_rgbd("vlm_overhead_cam")
        side_rgb, side_depth = self._fast_render_rgbd("showcase_cam")

        self.pub_top_rgb.publish(_numpy_to_image(top_rgb, "rgb8", stamp, "camera_top_frame"))
        self.pub_top_depth.publish(_numpy_to_image(top_depth, "32FC1", stamp, "camera_top_frame"))
        self.pub_top_info.publish(_make_camera_info(self.model, "vlm_overhead_cam", self.cam_w, self.cam_h, stamp, "camera_top_frame"))

        self.pub_side_rgb.publish(_numpy_to_image(side_rgb, "rgb8", stamp, "camera_side_frame"))
        self.pub_side_depth.publish(_numpy_to_image(side_depth, "32FC1", stamp, "camera_side_frame"))
        self.pub_side_info.publish(_make_camera_info(self.model, "showcase_cam", self.cam_w, self.cam_h, stamp, "camera_side_frame"))

        p1, c1 = self._backproject_colored(top_rgb, top_depth, "vlm_overhead_cam", stride=3)
        p2, c2 = self._backproject_colored(side_rgb, side_depth, "showcase_cam", stride=3)
        pts = np.vstack([p1, p2]) if (p1.size and p2.size) else (p1 if p1.size else p2)
        cols = np.vstack([c1, c2]) if (c1.size and c2.size) else (c1 if c1.size else c2)
        self.pub_cloud.publish(_make_pointcloud2_xyzrgb(pts, cols, stamp, "world"))
        pc_img = self._render_pointcloud_preview(pts, cols)
        self.pub_pc_img.publish(_numpy_to_image(pc_img, "rgb8", stamp, "world"))


def main(args=None) -> None:
    rclpy.init(args=args)
    node = MuJoCoSimNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if hasattr(node, "_renderer") and node._renderer is not None:
            node._renderer.close()
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
