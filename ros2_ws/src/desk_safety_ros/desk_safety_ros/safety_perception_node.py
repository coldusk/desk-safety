"""ROS 2 节点 2：纯传感器 RGB-D 感知 + VLM + 17 条安全规则 + TF2 + RViz2 Marker 节点。

严格传感器隔离：
- **完全不读取任何 MuJoCo XML 或布局文件中的坐标/尺寸！**
- 仅订阅 `/camera/top/*` 与 `/camera/side/*` 传感器话题，以及 TF2 中的相机外参；
- 估计桌面平面高度 `est_table_z`、融合双视角点云、运行 VLM（`use_vlm:=true`）或纯深度连通域分割（`use_vlm:=false`）、
  计算 PCA 主轴偏航角与锐利刀具木柄抓点；
- 调用 `safety.core.analyze` 执行 17 条统一安全规则；
- 广播每个感知物体的真实 TF2 坐标系 `world -> perceived_<id>`（RViz2 原生 RGB 三轴）；
- 发布 `/desk_safety/markers`（估计桌面、3D 有向包围框、红色半透明禁飞柱、悬浮 3D 位置/尺寸/朝向标签、起终点）；
- 提供 ROS 2 人工确认服务：`/desk_safety/confirm_liquid`、`/desk_safety/confirm_sharp`、`/desk_safety/rerun`。
"""
from __future__ import annotations

import base64
import io
import json
import math
from typing import Any

import numpy as np
import rclpy
from geometry_msgs.msg import Point, TransformStamped
from PIL import Image as PILImage
from rclpy.duration import Duration
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from scipy import ndimage
from sensor_msgs.msg import CameraInfo, Image
from std_msgs.msg import ColorRGBA, String
from std_srvs.srv import SetBool, Trigger
from tf2_ros import Buffer, TransformBroadcaster, TransformListener
from visualization_msgs.msg import Marker, MarkerArray

from desk_safety_ros import ensure_project_on_path, yaw_to_quat_xyzw

ensure_project_on_path()
from safety.core import (
    STATUS_CLARIFY,
    analyze,
    apply_liquid_clarification,
    apply_sharp_confirmation,
    validate_scene,
)
from safety.ledger import EvidenceLedger
from safety.provider import ProviderError, recognize
from sim.panda_scene import load_panda_layout


def _quat_to_rot_matrix(x: float, y: float, z: float, w: float) -> np.ndarray:
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    return np.array([
        [1 - 2 * (yy + zz), 2 * (xy - wz), 2 * (xz + wy)],
        [2 * (xy + wz), 1 - 2 * (xx + zz), 2 * (yz - wx)],
        [2 * (xz - wy), 2 * (yz + wx), 1 - 2 * (xx + yy)],
    ], dtype=np.float64)


def _estimate_pca_yaw(fg: np.ndarray) -> tuple[float, float]:
    if fg.shape[0] < 16:
        return 0.0, 1.0
    xy = fg[:, :2]
    centered = xy - xy.mean(axis=0, keepdims=True)
    cov = np.cov(centered.T)
    if not np.all(np.isfinite(cov)):
        return 0.0, 1.0
    eigvals, eigvecs = np.linalg.eigh(cov)
    idx_desc = np.argsort(eigvals)[::-1]
    l1, l2 = float(max(eigvals[idx_desc[0]], 1e-9)), float(max(eigvals[idx_desc[1]], 1e-9))
    major = eigvecs[:, idx_desc[0]]
    yaw = math.atan2(float(major[1]), float(major[0]))
    while yaw > math.pi * 0.5:
        yaw -= math.pi
    while yaw < -math.pi * 0.5:
        yaw += math.pi
    return yaw, l1 / l2


def _backproject_from_info(depth: np.ndarray, info: CameraInfo, cam_pos: np.ndarray, cam_mat: np.ndarray, stride: int = 2) -> np.ndarray:
    fx, fy, cx, cy = float(info.k[0]), float(info.k[4]), float(info.k[2]), float(info.k[5])
    sub_d = depth[::stride, ::stride]
    vs, us = np.indices(sub_d.shape)
    us = us.astype(np.float64) * stride
    vs = vs.astype(np.float64) * stride
    valid = np.isfinite(sub_d) & (sub_d > 0.08) & (sub_d < 3.0)
    x_cam = (us[valid] - cx) * sub_d[valid] / fx
    y_cam = (cy - vs[valid]) * sub_d[valid] / fy
    z_cam = -sub_d[valid]
    return np.stack([x_cam, y_cam, z_cam], axis=1) @ cam_mat.T + cam_pos


def _estimate_table_z(pts: np.ndarray) -> float:
    zs = pts[:, 2]
    zs = zs[(zs >= -0.25) & (zs <= 0.25)]
    if zs.size < 50:
        return 0.0
    hist, edges = np.histogram(zs, bins=100, range=(-0.25, 0.25))
    peak = int(np.argmax(hist))
    inliers = zs[(zs >= edges[peak]) & (zs <= edges[peak + 1])]
    return round(float(np.median(inliers)), 4)


def _match_semantics_by_geometry(clusters: list[dict[str, Any]], semantic_objs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """纯几何特征启发式匹配语义类别（完全不使用任何真值坐标，仅用于离线无 VLM 演示）。"""
    def _score(c: dict[str, Any], o: dict[str, Any]) -> float:
        sx, sy, hz = c["est_size_xyz"]
        area = sx * sy
        aspect = max(sx, sy) / max(min(sx, sy), 1e-3)
        cat = (o.get("category") or "").lower()
        if cat == "laptop":
            return abs(area - 0.052) * 20.0 + abs(hz - 0.16) * 8.0
        if cat == "power_strip":
            return abs(aspect - 3.4) * 0.8 + abs(hz - 0.032) * 15.0
        if cat == "knife":
            return abs(aspect - 6.0) * 0.6 + abs(hz - 0.028) * 18.0
        if cat in ("cup", "lidded_cup"):
            return abs(hz - 0.095) * 12.0 + abs(aspect - 1.2) * 0.6
        if cat == "bottle":
            return abs(hz - 0.16) * 10.0 + abs(aspect - 1.1) * 0.8
        return abs(hz - 0.072) * 10.0 + abs(area - 0.008) * 30.0

    pairs = []
    for li, o in enumerate(semantic_objs):
        for ci, c in enumerate(clusters):
            pairs.append((_score(c, o), li, ci))
    pairs.sort(key=lambda x: x[0])
    used_l, used_c = set(), set()
    out = []
    for _, li, ci in pairs:
        if li in used_l or ci in used_c:
            continue
        used_l.add(li)
        used_c.add(ci)
        e = dict(clusters[ci])
        e["id"] = semantic_objs[li]["id"]
        e["category"] = semantic_objs[li]["category"]
        out.append(e)
    return out


class SafetyPerceptionNode(Node):
    def __init__(self) -> None:
        super().__init__("safety_perception_node")
        self.declare_parameter("scene", "default_detour")
        self.declare_parameter("command", "")
        self.declare_parameter("use_vlm", False)
        self.declare_parameter("confirm_liquid", "")
        self.declare_parameter("confirm_sharp", "")

        self.scene_id = self.get_parameter("scene").get_parameter_value().string_value
        self.use_vlm = bool(self.get_parameter("use_vlm").get_parameter_value().bool_value)
        self.confirm_liquid = self.get_parameter("confirm_liquid").get_parameter_value().string_value.strip().lower()
        if self.confirm_liquid in ("true", "1"):
            self.confirm_liquid = "yes"
        elif self.confirm_liquid in ("false", "0"):
            self.confirm_liquid = "no"
        self.confirm_sharp = self.get_parameter("confirm_sharp").get_parameter_value().string_value.strip().lower()
        if self.confirm_sharp in ("true", "1"):
            self.confirm_sharp = "yes"
        elif self.confirm_sharp in ("false", "0"):
            self.confirm_sharp = "no"

        # 仅取默认指令与离线纯语义类别/风险标签（不读取任何坐标/尺寸）
        layout = load_panda_layout(scene_id=self.scene_id)
        self.command = (self.get_parameter("command").get_parameter_value().string_value or layout.get("default_command", "把白色陶瓷水杯放到电脑左边")).strip()
        self.semantic_only = [
            {
                "id": o["id"],
                "category": o["category"],
                "color": o.get("color", "unknown"),
                "material": o.get("material", "unknown"),
                "contains_liquid": o.get("contains_liquid"),
                "fill_level": o.get("fill_level", "unknown"),
                "fragile": o.get("fragile"),
                "electrical": o.get("electrical"),
                "sharp": o.get("sharp"),
                "evidence": o.get("evidence", "离线语义标签（不含坐标/尺寸）"),
            }
            for o in layout["objects"]
        ]

        self.top_rgb: np.ndarray | None = None
        self.top_depth: np.ndarray | None = None
        self.top_info: CameraInfo | None = None
        self.side_depth: np.ndarray | None = None
        self.side_info: CameraInfo | None = None

        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self)
        self.tf_broadcaster = TransformBroadcaster(self)

        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.pub_result = self.create_publisher(String, "/desk_safety/perception_json", latched)
        self.pub_markers = self.create_publisher(MarkerArray, "/desk_safety/markers", latched)

        self.create_subscription(Image, "/camera/top/image_raw", self._on_top_rgb, 5)
        self.create_subscription(Image, "/camera/top/depth", self._on_top_depth, 5)
        self.create_subscription(CameraInfo, "/camera/top/camera_info", self._on_top_info, 5)
        self.create_subscription(Image, "/camera/side/depth", self._on_side_depth, 5)
        self.create_subscription(CameraInfo, "/camera/side/camera_info", self._on_side_info, 5)

        self.create_service(SetBool, "/desk_safety/confirm_liquid", self._srv_confirm_liquid)
        self.create_service(SetBool, "/desk_safety/confirm_sharp", self._srv_confirm_sharp)
        self.create_service(SetBool, "/desk_safety/toggle_occlusion", self._srv_toggle_occlusion)
        self.create_service(Trigger, "/desk_safety/rerun", self._srv_rerun)

        self.ledger = EvidenceLedger(ttl_s=10.0)
        self.occluded_sim = False
        self.last_payload: dict[str, Any] | None = None
        self.completed_once = False
        self.timer = self.create_timer(0.5, self._tick)
        self.get_logger().info(f"安全感知节点已启动 (use_vlm={self.use_vlm}, cmd='{self.command}')")

    def _on_top_rgb(self, msg: Image) -> None:
        self.top_rgb = np.frombuffer(msg.data, dtype=np.uint8).reshape(msg.height, msg.width, 3)

    def _on_top_depth(self, msg: Image) -> None:
        self.top_depth = np.frombuffer(msg.data, dtype=np.float32).reshape(msg.height, msg.width).astype(np.float64)

    def _on_top_info(self, msg: CameraInfo) -> None:
        self.top_info = msg

    def _on_side_depth(self, msg: Image) -> None:
        self.side_depth = np.frombuffer(msg.data, dtype=np.float32).reshape(msg.height, msg.width).astype(np.float64)

    def _on_side_info(self, msg: CameraInfo) -> None:
        self.side_info = msg

    def _srv_confirm_liquid(self, req: SetBool.Request, resp: SetBool.Response):
        self.confirm_liquid = "yes" if req.data else "no"
        ok, msg = self._run_pipeline()
        resp.success = ok
        resp.message = msg
        return resp

    def _srv_confirm_sharp(self, req: SetBool.Request, resp: SetBool.Response):
        self.confirm_sharp = "yes" if req.data else "no"
        ok, msg = self._run_pipeline()
        resp.success = ok
        resp.message = msg
        return resp

    def _srv_toggle_occlusion(self, req: SetBool.Request, resp: SetBool.Response):
        self.occluded_sim = bool(req.data)
        ok, msg = self._run_pipeline()
        resp.success = ok
        resp.message = f"CRoSS 遮挡态={'开启(保守悬停)' if self.occluded_sim else '解除(同身份复测恢复)'} | {msg}"
        return resp

    def _srv_rerun(self, req: Trigger.Request, resp: Trigger.Response):
        ok, msg = self._run_pipeline()
        resp.success = ok
        resp.message = msg
        return resp

    def _tick(self) -> None:
        if not self.completed_once:
            ok, _ = self._run_pipeline()
            if ok:
                self.completed_once = True
        elif self.last_payload is not None:
            # 持续刷新 TF2 坐标系与 Marker，保证 RViz2 晚启动也能完整显示框/禁飞柱/标签
            self._broadcast_object_tfs(self.last_payload.get("objects_3d", []))
            self._publish_markers(self.last_payload)

    def _lookup_cam_tf(self, frame_id: str) -> tuple[np.ndarray, np.ndarray] | None:
        try:
            tf = self.tf_buffer.lookup_transform("world", frame_id, rclpy.time.Time(), timeout=Duration(seconds=0.2))
            t = tf.transform.translation
            q = tf.transform.rotation
            return np.array([t.x, t.y, t.z], dtype=np.float64), _quat_to_rot_matrix(q.x, q.y, q.z, q.w)
        except Exception:
            return None

    def _run_pipeline(self) -> tuple[bool, str]:
        if any(x is None for x in (self.top_rgb, self.top_depth, self.top_info, self.side_depth, self.side_info)):
            return False, "等待双视角 RGB-D 传感器话题..."
        top_tf = self._lookup_cam_tf("camera_top_frame")
        side_tf = self._lookup_cam_tf("camera_side_frame")
        if top_tf is None or side_tf is None:
            return False, "等待相机 TF 外参..."

        top_pos, top_mat = top_tf
        side_pos, side_mat = side_tf
        pts_top = _backproject_from_info(self.top_depth, self.top_info, top_pos, top_mat, stride=2)
        pts_side = _backproject_from_info(self.side_depth, self.side_info, side_pos, side_mat, stride=2)
        fused = np.vstack([pts_top, pts_side])
        est_table_z = _estimate_table_z(pts_top)

        # 1. 语义识别（VLM API 或离线纯深度连通域 + 几何特征标签匹配）
        task_spec = None
        if self.use_vlm:
            buf = io.BytesIO()
            PILImage.fromarray(self.top_rgb).save(buf, format="JPEG", quality=90)
            data_url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            try:
                scene, task_spec = recognize(data_url, self.command)
                source = "vlm_api"
            except ProviderError as exc:
                self.get_logger().error(f"VLM API 调用失败：{exc}")
                return False, str(exc)
            estimates = self._crop_and_estimate(scene.get("objects", []), self.top_depth, self.top_info, top_pos, top_mat, fused, est_table_z)
        else:
            scene = validate_scene({"objects": self.semantic_only})
            source = "ros_rgbd_depth_only"
            clusters = self._depth_only_clusters(self.top_depth, self.top_info, top_pos, top_mat, est_table_z)
            matched = _match_semantics_by_geometry(clusters, self.semantic_only)
            estimates = self._refine_fused(matched, fused, est_table_z)

        # 2. 安全规则判定（17 条规则）
        analysis = analyze(scene, self.command, task_spec=task_spec, use_rules=True, source=source)
        target_id = analysis.get("task", {}).get("target_id")
        if self.confirm_liquid in ("yes", "no") and analysis.get("status") == STATUS_CLARIFY and target_id:
            scene, _ = apply_liquid_clarification(scene, target_id, self.confirm_liquid == "yes")
            analysis = analyze(scene, self.command, task_spec=task_spec, use_rules=True, source=source)
        if self.confirm_sharp in ("yes", "no") and analysis.get("status") == STATUS_CLARIFY and target_id:
            scene, _ = apply_sharp_confirmation(scene, target_id, self.confirm_sharp == "yes")
            analysis = analyze(scene, self.command, task_spec=task_spec, use_rules=True, source=source)

        # 2.5 CRoSS 证据账本维护（遮挡期间保守保留风险、拒绝解除保护，仅同身份复测后恢复）
        occluded_ids = {target_id} if (self.occluded_sim and target_id) else set()
        ledger_ev = self.ledger.observe_and_maintain(scene, command=self.command, occluded_ids=occluded_ids)
        if self.occluded_sim or not ledger_ev.get("admitted", True):
            analysis = dict(analysis)
            analysis["status"] = STATUS_CLARIFY
            analysis["clarifications"] = list(analysis.get("clarifications", [])) + [
                "CRoSS 证据账本遮挡悬停：目标处于遮挡态，拒绝解除原禁飞保护，等待同身份复测恢复。"
            ]

        est_by_id = {e["id"]: e for e in estimates}
        objs_by_id = {o["id"]: o for o in scene.get("objects", [])}

        def _find_est(oid: str | None):
            if oid and oid in est_by_id:
                return est_by_id[oid]
            if oid and oid in objs_by_id:
                cat = (objs_by_id[oid].get("category") or "").lower()
                for e in estimates:
                    ec = (e.get("category") or "").lower()
                    if ec == cat or (cat in ("cup", "lidded_cup") and ec in ("cup", "lidded_cup")):
                        return e
            return None

        target_id = analysis.get("task", {}).get("target_id")
        dest_id = analysis.get("task", {}).get("destination_id")
        t_est = _find_est(target_id)
        d_est = _find_est(dest_id)

        max_h = max((float(e["est_size_xyz"][2]) for e in estimates), default=0.16)
        cruise_z = est_table_z + max(0.20, max_h + 0.06)

        # 3. 由传感器实测尺寸生成电子设备红色禁飞柱
        rule_ids = {c["rule_id"] for c in analysis.get("constraints", [])}
        nofly_zones = []
        if rule_ids & {"LIQUID_ELECTRICAL", "SHARP_ELECTRICAL_PROHIBIT"}:
            for o in scene.get("objects", []):
                if o.get("electrical") is True:
                    eo = _find_est(o["id"])
                    if eo is not None:
                        hx = float(eo["est_size_xyz"][0]) * 0.5
                        hy = float(eo["est_size_xyz"][1]) * 0.5
                        hz = float(eo["est_size_xyz"][2])
                        nofly_zones.append({
                            "id": eo["id"],
                            "center": list(eo["est_xy"]),
                            "radius": round(math.hypot(hx, hy) + 0.045, 4),
                            "height": round(max(cruise_z - est_table_z + 0.08, hz + 0.14), 4),
                        })

        start_xyz = goal_xyz = None
        grasp_yaw_deg = 0.0
        if t_est is not None and d_est is not None:
            start_xyz = [t_est["est_xy"][0], t_est["est_xy"][1], t_est["est_grasp_z"]]
            grasp_yaw_deg = float(t_est.get("est_yaw_deg", 0.0))
            d_hy = float(d_est["est_size_xyz"][1]) * 0.5
            t_hy = float(t_est["est_size_xyz"][1]) * 0.5
            t_h = float(t_est["est_size_xyz"][2])
            place_z = est_table_z + max(0.011, t_h * 0.50)
            goal_xyz = [d_est["est_xy"][0], d_est["est_xy"][1] + d_hy + t_hy + 0.085, round(place_z, 4)]

        payload = {
            "source": source,
            "command": self.command,
            "status": analysis["status"],
            "clarifications": analysis.get("clarifications", []),
            "blocked_reasons": analysis.get("blocked_reasons", []),
            "constraints": analysis.get("constraints", []),
            "est_table_z_m": est_table_z,
            "cruise_z_m": round(cruise_z, 4),
            "grasp_yaw_deg": grasp_yaw_deg,
            "start_xyz": start_xyz,
            "goal_xyz": goal_xyz,
            "nofly_zones": nofly_zones,
            "objects_3d": estimates,
            "task": analysis.get("task", {}),
            "ledger": {
                "occluded": self.occluded_sim,
                "admitted": bool(ledger_ev.get("admitted", True)),
                "commit_version": ledger_ev.get("commit_version"),
            },
        }
        self.last_payload = payload

        msg = String()
        msg.data = json.dumps(payload, ensure_ascii=False)
        self.pub_result.publish(msg)
        self._broadcast_object_tfs(estimates)
        self._publish_markers(payload)

        summary = f"source={source}, status={analysis['status']}, objects={len(estimates)}, rules={len(analysis.get('constraints', []))}"
        self.get_logger().info(f"感知与安全分析完成: {summary}")
        return True, summary

    def _depth_only_clusters(self, depth, info, cam_pos, cam_mat, desk_z) -> list[dict[str, Any]]:
        fx, fy, cx, cy = float(info.k[0]), float(info.k[4]), float(info.k[2]), float(info.k[5])
        h, w = depth.shape[:2]
        vs, us = np.indices((h, w))
        valid = np.isfinite(depth) & (depth > 0.08) & (depth < 3.0)
        pts = np.stack([(us - cx) * depth / fx, (cy - vs) * depth / fy, -depth], axis=-1) @ cam_mat.T + cam_pos
        fg_mask = (
            valid
            & (pts[..., 0] >= 0.18) & (pts[..., 0] <= 0.82)
            & (pts[..., 1] >= -0.50) & (pts[..., 1] <= 0.50)
            & (pts[..., 2] > desk_z + 0.008) & (pts[..., 2] < desk_z + 0.30)
        )
        labeled, n = ndimage.label(fg_mask)
        clusters = []
        for idx in range(1, n + 1):
            mask = labeled == idx
            npix = int(np.count_nonzero(mask))
            if npix < 80:
                continue
            fg = pts[mask]
            p05, p95 = np.percentile(fg, 5, axis=0), np.percentile(fg, 95, axis=0)
            cxy = [float(0.5 * (p05[0] + p95[0])), float(0.5 * (p05[1] + p95[1]))]
            sx, sy, hz = max(0.02, float(p95[0] - p05[0])), max(0.02, float(p95[1] - p05[1])), max(0.015, float(p95[2] - desk_z))
            clusters.append({
                "id": f"cluster_{idx}",
                "category": "unknown",
                "est_xy": [round(cxy[0], 4), round(cxy[1], 4)],
                "est_pos_3d": [round(cxy[0], 4), round(cxy[1], 4), round(desk_z + hz * 0.5, 4)],
                "est_size_xyz": [round(sx, 4), round(sy, 4), round(hz, 4)],
                "est_grasp_z": round(desk_z + max(0.011, hz * 0.50), 4),
                "num_points": npix,
            })
        return clusters

    def _crop_and_estimate(self, objects, depth, info, cam_pos, cam_mat, fused, desk_z) -> list[dict[str, Any]]:
        fx, fy, cx, cy = float(info.k[0]), float(info.k[4]), float(info.k[2]), float(info.k[5])
        h, w = depth.shape[:2]
        raw_ests = []
        for o in objects:
            bb = o.get("bbox")
            if not (isinstance(bb, list) and len(bb) == 4):
                continue
            u1, u2 = max(0, int(bb[0] * w)), min(w, max(1, int(bb[2] * w)))
            v1, v2 = max(0, int(bb[1] * h)), min(h, max(1, int(bb[3] * h)))
            sub_d = depth[v1:v2, u1:u2]
            valid = np.isfinite(sub_d) & (sub_d > 0.08) & (sub_d < 3.0)
            if not np.any(valid):
                continue
            vs, us = np.nonzero(valid)
            ds = sub_d[valid]
            pts = np.stack([(us + u1 - cx) * ds / fx, (cy - (vs + v1)) * ds / fy, -ds], axis=1) @ cam_mat.T + cam_pos
            fg = pts[(pts[:, 2] > desk_z + 0.004) & (pts[:, 2] < desk_z + 0.35)]
            if fg.shape[0] < 10:
                continue
            p05, p95 = np.percentile(fg, 5, axis=0), np.percentile(fg, 95, axis=0)
            cxy = [float(0.5 * (p05[0] + p95[0])), float(0.5 * (p05[1] + p95[1]))]
            sx, sy, hz = max(0.02, float(p95[0] - p05[0])), max(0.02, float(p95[1] - p05[1])), max(0.015, float(p95[2] - desk_z))
            raw_ests.append({
                "id": o["id"],
                "category": o.get("category", "unknown"),
                "est_xy": [round(cxy[0], 4), round(cxy[1], 4)],
                "est_pos_3d": [round(cxy[0], 4), round(cxy[1], 4), round(desk_z + hz * 0.5, 4)],
                "est_size_xyz": [round(sx, 4), round(sy, 4), round(hz, 4)],
                "est_grasp_z": round(desk_z + max(0.011, hz * 0.50), 4),
                "num_points": int(fg.shape[0]),
            })
        return self._refine_fused(raw_ests, fused, desk_z)

    def _refine_fused(self, estimates: list[dict[str, Any]], fused: np.ndarray, desk_z: float) -> list[dict[str, Any]]:
        out_list = []
        for e in estimates:
            cx, cy = float(e["est_xy"][0]), float(e["est_xy"][1])
            hx, hy = float(e["est_size_xyz"][0]) * 0.5 + 0.025, float(e["est_size_xyz"][1]) * 0.5 + 0.025
            hz = float(e["est_size_xyz"][2])
            cat = (e.get("category") or "").lower()
            ztol = 0.004 if cat in ("power_strip", "knife") else 0.008
            fg = fused[
                (fused[:, 0] >= cx - hx) & (fused[:, 0] <= cx + hx)
                & (fused[:, 1] >= cy - hy) & (fused[:, 1] <= cy + hy)
                & (fused[:, 2] > desk_z + ztol) & (fused[:, 2] < desk_z + max(0.30, hz + 0.08))
            ]
            out = dict(e)
            if fg.shape[0] >= 24:
                p05, p95 = np.percentile(fg, 5, axis=0), np.percentile(fg, 95, axis=0)
                cxy = [float(0.5 * (p05[0] + p95[0])), float(0.5 * (p05[1] + p95[1]))]
                sx, sy, hz2 = max(0.02, float(p95[0] - p05[0])), max(0.02, float(p95[1] - p05[1])), max(0.015, float(p95[2] - desk_z))
                major_yaw, ratio = _estimate_pca_yaw(fg)
                # 水杯等圆柱容器保持 yaw=0 避免侧柄干扰夹爪闭合
                gyaw = major_yaw if (ratio >= 1.35 and cat not in ("cup", "lidded_cup", "bottle")) else 0.0
                out["est_xy"] = [round(cxy[0], 4), round(cxy[1], 4)]
                out["est_pos_3d"] = [round(cxy[0], 4), round(cxy[1], 4), round(desk_z + hz2 * 0.5, 4)]
                out["est_size_xyz"] = [round(sx, 4), round(sy, 4), round(hz2, 4)]
                out["est_grasp_z"] = round(desk_z + max(0.011, hz2 * 0.50), 4)
                out["est_yaw_deg"] = round(math.degrees(gyaw), 1)
                out["handle_detected"] = False
                if cat == "knife" and ratio >= 1.8:
                    major = np.array([math.cos(major_yaw), math.sin(major_yaw)])
                    proj = (fg[:, :2] - np.array(cxy)) @ major
                    neg_p, pos_p = fg[proj < 0], fg[proj >= 0]
                    if neg_p.shape[0] >= 12 and pos_p.shape[0] >= 12:
                        hp = neg_p if neg_p[:, 2].mean() >= pos_p[:, 2].mean() else pos_p
                        hxy = np.median(hp[:, :2], axis=0)
                        htop = float(np.percentile(hp[:, 2], 95))
                        out["est_xy"] = [round(float(hxy[0]), 4), round(float(hxy[1]), 4)]
                        out["est_grasp_z"] = round(desk_z + max(0.021, (htop - desk_z) * 0.78), 4)
                        out["handle_detected"] = True
                out["num_points"] = int(fg.shape[0])
            else:
                out["est_yaw_deg"] = 0.0
            out_list.append(out)
        return out_list

    def _broadcast_object_tfs(self, estimates: list[dict[str, Any]]) -> None:
        stamp = self.get_clock().now().to_msg()
        tfs = []
        for e in estimates:
            t = TransformStamped()
            t.header.stamp = stamp
            t.header.frame_id = "world"
            t.child_frame_id = f"perceived_{e['id']}"
            t.transform.translation.x = float(e["est_xy"][0])
            t.transform.translation.y = float(e["est_xy"][1])
            t.transform.translation.z = float(e["est_pos_3d"][2])
            qx, qy, qz, qw = yaw_to_quat_xyzw(math.radians(float(e.get("est_yaw_deg", 0.0))))
            t.transform.rotation.x, t.transform.rotation.y, t.transform.rotation.z, t.transform.rotation.w = qx, qy, qz, qw
            tfs.append(t)
        if tfs:
            self.tf_broadcaster.sendTransform(tfs)

    def _publish_markers(self, payload: dict[str, Any]) -> None:
        stamp = self.get_clock().now().to_msg()
        arr = MarkerArray()
        clear = Marker()
        clear.action = Marker.DELETEALL
        arr.markers.append(clear)

        tz = float(payload["est_table_z_m"])

        # 1. 估计桌面半透明参考板
        tbl = Marker()
        tbl.header.stamp = stamp
        tbl.header.frame_id = "world"
        tbl.ns = "table_est"
        tbl.id = 0
        tbl.type = Marker.CUBE
        tbl.action = Marker.ADD
        tbl.pose.position.x = 0.50
        tbl.pose.position.y = 0.0
        tbl.pose.position.z = tz - 0.015
        tbl.pose.orientation.w = 1.0
        tbl.scale.x, tbl.scale.y, tbl.scale.z = 0.68, 1.04, 0.03
        tbl.color = ColorRGBA(r=0.72, g=0.54, b=0.36, a=0.28)
        arr.markers.append(tbl)

        # 2. 每个感知物体的 3D 框 + 悬浮坐标标签
        for idx, e in enumerate(payload.get("objects_3d", [])):
            ox, oy = float(e["est_xy"][0]), float(e["est_xy"][1])
            sx, sy, hz = (float(v) for v in e["est_size_xyz"])
            yaw_rad = math.radians(float(e.get("est_yaw_deg", 0.0)))
            qx, qy, qz, qw = yaw_to_quat_xyzw(yaw_rad)

            box = Marker()
            box.header.stamp = stamp
            box.header.frame_id = "world"
            box.ns = "object_boxes"
            box.id = idx * 2
            box.type = Marker.CUBE
            box.action = Marker.ADD
            box.pose.position.x, box.pose.position.y, box.pose.position.z = ox, oy, tz + hz * 0.5
            box.pose.orientation.x, box.pose.orientation.y, box.pose.orientation.z, box.pose.orientation.w = qx, qy, qz, qw
            box.scale.x, box.scale.y, box.scale.z = sx, sy, hz
            box.color = ColorRGBA(r=0.20, g=0.72, b=0.98, a=0.25)
            arr.markers.append(box)

            txt = Marker()
            txt.header.stamp = stamp
            txt.header.frame_id = "world"
            txt.ns = "object_labels"
            txt.id = idx * 2 + 1
            txt.type = Marker.TEXT_VIEW_FACING
            txt.action = Marker.ADD
            txt.pose.position.x, txt.pose.position.y, txt.pose.position.z = ox, oy, tz + hz + 0.05
            txt.pose.orientation.w = 1.0
            txt.scale.z = 0.022
            txt.color = ColorRGBA(r=1.0, g=0.98, b=0.88, a=1.0)
            # RViz2 Jazzy 的 Ogre Next 对多行/特殊符号 TEXT_VIEW_FACING 易错位，改用精简单行纯 ASCII
            htag = " [H]" if e.get("handle_detected") else ""
            txt.text = f"{e['id']}{htag} ({ox:.2f},{oy:.2f},{e['est_pos_3d'][2]:.2f})"
            arr.markers.append(txt)

        # 3. 半透明禁飞柱（正常红色；CRoSS 遮挡悬停态高亮为橙色警示）
        is_occ = bool((payload.get("ledger") or {}).get("occluded"))
        for idx, z in enumerate(payload.get("nofly_zones", [])):
            cyl = Marker()
            cyl.header.stamp = stamp
            cyl.header.frame_id = "world"
            cyl.ns = "nofly_zones"
            cyl.id = idx
            cyl.type = Marker.CYLINDER
            cyl.action = Marker.ADD
            cyl.pose.position.x = float(z["center"][0])
            cyl.pose.position.y = float(z["center"][1])
            cyl.pose.position.z = tz + float(z["height"]) * 0.5
            cyl.pose.orientation.w = 1.0
            cyl.scale.x = float(z["radius"]) * 2.0
            cyl.scale.y = float(z["radius"]) * 2.0
            cyl.scale.z = float(z["height"])
            cyl.color = ColorRGBA(r=1.0, g=0.55, b=0.0, a=0.42) if is_occ else ColorRGBA(r=0.95, g=0.18, b=0.18, a=0.22)
            arr.markers.append(cyl)

        # 4. 起终点球体
        for mid, pt, col in (
            (0, payload.get("start_xyz"), ColorRGBA(r=0.98, g=0.80, b=0.12, a=0.95)),
            (1, payload.get("goal_xyz"), ColorRGBA(r=0.22, g=0.74, b=0.98, a=0.95)),
        ):
            if not pt:
                continue
            sp = Marker()
            sp.header.stamp = stamp
            sp.header.frame_id = "world"
            sp.ns = "waypoints"
            sp.id = mid
            sp.type = Marker.SPHERE
            sp.action = Marker.ADD
            sp.pose.position.x, sp.pose.position.y, sp.pose.position.z = float(pt[0]), float(pt[1]), float(pt[2])
            sp.pose.orientation.w = 1.0
            sp.scale.x = sp.scale.y = sp.scale.z = 0.026
            sp.color = col
            arr.markers.append(sp)

        self.pub_markers.publish(arr)


def main(args=None) -> None:
    rclpy.init(args=args)
    node = SafetyPerceptionNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
