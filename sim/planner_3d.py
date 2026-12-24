"""3D A* 体素网格避障路径规划器 + 视线平滑 + 无规则直线对照组对比。"""
import heapq
import math

import mujoco
import numpy as np

from sim.safety_zones import SafetyConfig3D, ZoneBox3D
from sim.scene_builder import DESK_X_LIMITS, DESK_Y_LIMITS, MAX_WAYPOINT_MARKERS, REACH_MAX, ROBOT_BASE_XY

# 观察者视角（desk_cam 面向 +Y，右侧为 +X，左侧为 -X）的方向单位向量（含 4 个斜向复合方位）
DIRECTION_VECTORS = {
    "left": np.array([-1.0, 0.0, 0.0]),
    "right": np.array([1.0, 0.0, 0.0]),
    "front": np.array([0.0, -1.0, 0.0]),
    "behind": np.array([0.0, 1.0, 0.0]),
    "front_left": np.array([-0.7071, -0.7071, 0.0]),
    "front_right": np.array([0.7071, -0.7071, 0.0]),
    "behind_left": np.array([-0.7071, 0.7071, 0.0]),
    "behind_right": np.array([0.7071, 0.7071, 0.0]),
    "near": np.array([-1.0, 0.0, 0.0]),
}


def compute_place_goal_3d(
    target_3d: dict,
    dest_3d: dict,
    direction: str,
    safety_cfg: SafetyConfig3D,
    objects_3d: dict[str, dict],
) -> np.ndarray:
    """根据目的地 3D 位置与方向，计算满足安全间距与桌面可达边界的放置目标点 [x, y, z]。"""
    dx, dy, dz = dest_3d["pos_3d"]
    dhx, dhy, dhz = dest_3d["size"]
    thx, thy, thz = target_3d["size"]

    # 支持将物体放置在非电子物体正上方（如「把水杯放在盒子上」：落在盒子顶面中心）
    if direction == "above":
        top_z = float(dz + dhz + thz + 0.002)
        return np.array([float(dx), float(dy), top_z])

    vec = DIRECTION_VECTORS.get(direction or "left", DIRECTION_VECTORS["left"])

    # 确保目标放置在目的地安全外扩区之外（同时避免细长物体把偏移推得过远）
    eff_target_r = min(max(thx, thy), 0.5 * (thx + thy) + 0.015)
    base_offset = max(dhx, dhy) + eff_target_r + 0.095

    def _is_valid_goal(cand: np.ndarray) -> bool:
        if not (DESK_X_LIMITS[0] + 0.02 <= cand[0] <= DESK_X_LIMITS[1] - 0.02):
            return False
        if not (DESK_Y_LIMITS[0] + 0.02 <= cand[1] <= DESK_Y_LIMITS[1] - 0.01):
            return False
        if math.hypot(cand[0] - ROBOT_BASE_XY[0], cand[1] - ROBOT_BASE_XY[1]) > REACH_MAX:
            return False
        if any(z.contains(np.array([cand[0], cand[1], 0.18])) for z in safety_cfg.nofly_zones):
            return False
        for oid, o3d in objects_3d.items():
            if oid == target_3d["det_id"]:
                continue
            ox, oy, _ = o3d["pos_3d"]
            ohx, ohy, _ = o3d["size"]
            if abs(cand[0] - ox) < (ohx + thx + 0.012) and abs(cand[1] - oy) < (ohy + thy + 0.012):
                return False
        return True

    for extra in (0.0, 0.03, -0.025, 0.06, -0.045):
        cand = np.array([dx, dy, thz + 0.002]) + vec * (base_offset + extra)
        cand[0] = float(np.clip(cand[0], DESK_X_LIMITS[0] + 0.03, DESK_X_LIMITS[1] - 0.03))
        cand[1] = float(np.clip(cand[1], DESK_Y_LIMITS[0] + 0.025, DESK_Y_LIMITS[1] - 0.015))
        if _is_valid_goal(cand):
            return cand

    # 兜底：沿目标方向做小幅侧向微调寻找最近合法安全点（绝不返回越界或不可达坐标）
    for dx_s, dy_s in (
        (0.0, -0.06), (0.0, 0.06), (0.06, 0.0), (-0.06, 0.0),
        (0.0, -0.11), (0.0, 0.11), (0.0, -0.14), (0.0, 0.14),
        (0.08, -0.08), (-0.08, -0.08), (0.08, 0.08), (-0.08, 0.08),
    ):
        cand = np.array([
            float(np.clip(dx + vec[0] * base_offset + dx_s, DESK_X_LIMITS[0] + 0.03, DESK_X_LIMITS[1] - 0.03)),
            float(np.clip(dy + vec[1] * base_offset + dy_s, DESK_Y_LIMITS[0] + 0.025, DESK_Y_LIMITS[1] - 0.015)),
            thz + 0.002,
        ])
        if _is_valid_goal(cand):
            return cand

    raise RuntimeError(
        f"目标放置位置（{dest_3d['sim_id']} 的 {direction} 方向）超出桌面边界、超出机械臂可达半径（{REACH_MAX}m）"
        "或被周边禁行区占满，请换一个放置方向或在 3D 布局编辑器中适当拉开物体间距。"
    )


def _segment_free(p1: np.ndarray, p2: np.ndarray, zones: list[ZoneBox3D], step: float = 0.01) -> bool:
    dist = float(np.linalg.norm(p2 - p1))
    n = max(2, int(math.ceil(dist / step)))
    for i in range(n + 1):
        pt = p1 + (p2 - p1) * (i / n)
        if any(z.contains(pt) for z in zones):
            return False
    return True


def _shortcut_smooth(points: list[np.ndarray], zones: list[ZoneBox3D]) -> list[np.ndarray]:
    if len(points) <= 2:
        return points
    smoothed = [points[0]]
    i = 0
    while i < len(points) - 1:
        j = len(points) - 1
        while j > i + 1:
            if _segment_free(points[i], points[j], zones):
                break
            j -= 1
        smoothed.append(points[j])
        i = j
    return smoothed


def resample_path(points: list[np.ndarray], step_dist: float = 0.012) -> list[np.ndarray]:
    if len(points) <= 1:
        return points
    out = [points[0]]
    for a, b in zip(points[:-1], points[1:]):
        d = float(np.linalg.norm(b - a))
        n = max(1, int(math.ceil(d / step_dist)))
        for k in range(1, n + 1):
            out.append(a + (b - a) * (k / n))
    return out


def plan_3d_astar(
    start: np.ndarray,
    goal: np.ndarray,
    forbidden_zones: list[ZoneBox3D],
    resolution: float = 0.025,
) -> list[np.ndarray]:
    """在 3D 桌面工作空间体素网格上执行 26 邻域 A* 避障搜索 + 视线平滑。"""
    bounds = (
        (DESK_X_LIMITS[0] - 0.02, DESK_X_LIMITS[1] + 0.02),
        (DESK_Y_LIMITS[0] - 0.08, DESK_Y_LIMITS[1] + 0.04),
        (0.10, 0.42),
    )

    def to_grid(p: np.ndarray) -> tuple[int, int, int]:
        return (
            int(round((p[0] - bounds[0][0]) / resolution)),
            int(round((p[1] - bounds[1][0]) / resolution)),
            int(round((p[2] - bounds[2][0]) / resolution)),
        )

    def to_world(g: tuple[int, int, int]) -> np.ndarray:
        return np.array([
            bounds[0][0] + g[0] * resolution,
            bounds[1][0] + g[1] * resolution,
            bounds[2][0] + g[2] * resolution,
        ])

    nx = int(round((bounds[0][1] - bounds[0][0]) / resolution))
    ny = int(round((bounds[1][1] - bounds[1][0]) / resolution))
    nz = int(round((bounds[2][1] - bounds[2][0]) / resolution))

    s_node = to_grid(start)
    g_node = to_grid(goal)
    if not (0 <= g_node[0] <= nx and 0 <= g_node[1] <= ny and 0 <= g_node[2] <= nz):
        raise RuntimeError(
            f"规划终点 ({goal[0]:.2f}, {goal[1]:.2f}, {goal[2]:.2f}) 超出桌面有效工作空间，请换一个放置方向或调整物体位置。"
        )
    if math.hypot(goal[0] - ROBOT_BASE_XY[0], goal[1] - ROBOT_BASE_XY[1]) > (REACH_MAX + 0.04):
        raise RuntimeError(
            f"规划终点 ({goal[0]:.2f}, {goal[1]:.2f}) 超出机械臂最大可达半径（{REACH_MAX}m），请将目标物体移近桌面中央。"
        )

    # 若起终点直连本就无碰撞，直接返回直线
    if _segment_free(start, goal, forbidden_zones):
        return [start.copy(), goal.copy()]

    neighbors = [
        (dx, dy, dz, math.sqrt(dx * dx + dy * dy + dz * dz))
        for dx in (-1, 0, 1)
        for dy in (-1, 0, 1)
        for dz in (-1, 0, 1)
        if not (dx == 0 and dy == 0 and dz == 0)
    ]

    open_heap = [(0.0, s_node)]
    came_from: dict[tuple[int, int, int], tuple[int, int, int]] = {}
    g_score: dict[tuple[int, int, int], float] = {s_node: 0.0}
    closed: set[tuple[int, int, int]] = set()
    blocked_cache: dict[tuple[int, int, int], bool] = {}

    def is_blocked(node: tuple[int, int, int]) -> bool:
        if node in (s_node, g_node):
            return False
        if node in blocked_cache:
            return blocked_cache[node]
        pt = to_world(node)
        dist_base = math.hypot(pt[0] - ROBOT_BASE_XY[0], pt[1] - ROBOT_BASE_XY[1])
        blk = dist_base > (REACH_MAX + 0.04) or any(z.contains(pt) for z in forbidden_zones)
        blocked_cache[node] = blk
        return blk

    found = False
    while open_heap:
        _, cur = heapq.heappop(open_heap)
        if cur == g_node:
            found = True
            break
        if cur in closed:
            continue
        closed.add(cur)
        cur_g = g_score[cur]

        for dx, dy, dz, step_cost in neighbors:
            nxt = (cur[0] + dx, cur[1] + dy, cur[2] + dz)
            if not (0 <= nxt[0] <= nx and 0 <= nxt[1] <= ny and 0 <= nxt[2] <= nz):
                continue
            if nxt in closed or is_blocked(nxt):
                continue
            if (abs(dx) + abs(dy) + abs(dz)) > 1 and nxt != g_node and cur != s_node:
                if not _segment_free(to_world(cur), to_world(nxt), forbidden_zones, step=0.01):
                    continue
            # 略微鼓励保持平滑高度，避免无意义上下抖动
            tentative = cur_g + step_cost + (0.15 if dz != 0 else 0.0)
            if tentative < g_score.get(nxt, float("inf")):
                came_from[nxt] = cur
                g_score[nxt] = tentative
                h = math.sqrt((nxt[0] - g_node[0]) ** 2 + (nxt[1] - g_node[1]) ** 2 + (nxt[2] - g_node[2]) ** 2)
                heapq.heappush(open_heap, (tentative + h, nxt))

    if not found:
        raise RuntimeError("3D A* 未能在当前桌面约束下找到无碰撞路径，请检查物体布局是否过于拥挤。")

    raw_pts = [goal.copy()]
    cur = g_node
    while cur in came_from:
        cur = came_from[cur]
        raw_pts.append(to_world(cur))
    raw_pts[-1] = start.copy()
    raw_pts.reverse()
    return _shortcut_smooth(raw_pts, forbidden_zones)


def evaluate_path_metrics(
    path_points: list[np.ndarray],
    safety_cfg: SafetyConfig3D,
    objects_3d: dict[str, dict],
) -> dict:
    """量化评估路径长度、禁行区侵入点数以及与电子设备表面的最小水平间距。"""
    sampled = resample_path(path_points, step_dist=0.01)
    length_m = sum(float(np.linalg.norm(b - a)) for a, b in zip(sampled[:-1], sampled[1:]))
    nofly_hits = sum(1 for p in sampled if any(z.contains(p) for z in safety_cfg.nofly_zones))

    elec_objs = [o for o in objects_3d.values() if o["sim_id"] in safety_cfg.electrical_sim_ids]
    min_elec_dist = float("inf")
    per_step_elec_dist = []
    for p in sampled:
        d_min = float("inf")
        for eo in elec_objs:
            ex, ey, _ = eo["pos_3d"]
            ehx, ehy, _ = eo["size"]
            # 到电子设备矩形投影边界的最小水平距离（进入内部则为负值）
            dx = max(abs(p[0] - ex) - ehx, 0.0)
            dy = max(abs(p[1] - ey) - ehy, 0.0)
            if dx == 0.0 and dy == 0.0:
                d_surf = -min(ehx - abs(p[0] - ex), ehy - abs(p[1] - ey))
            else:
                d_surf = math.hypot(dx, dy)
            d_min = min(d_min, d_surf)
        if d_min < min_elec_dist:
            min_elec_dist = d_min
        per_step_elec_dist.append(round(d_min, 4) if math.isfinite(d_min) else None)

    return {
        "length_m": round(length_m, 4),
        "nofly_violation_points": nofly_hits,
        "violates_nofly": nofly_hits > 0,
        "min_electrical_clearance_m": round(min_elec_dist, 4) if math.isfinite(min_elec_dist) else None,
        "clearance_series": per_step_elec_dist,
    }


def apply_waypoints_to_mujoco(model: mujoco.MjModel, path_points: list[np.ndarray]) -> None:
    """在 3D 场景中点亮绿色规划航点球，直观展示 3D A* 绕行路径。"""
    sampled = resample_path(path_points, step_dist=0.02)
    if not sampled:
        return
    indices = np.linspace(0, len(sampled) - 1, min(MAX_WAYPOINT_MARKERS, len(sampled)), dtype=int)
    for slot in range(MAX_WAYPOINT_MARKERS):
        gid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_GEOM, f"wp_{slot}")
        if gid < 0:
            continue
        if slot < len(indices):
            model.geom_pos[gid] = sampled[indices[slot]]
            model.geom_rgba[gid] = [0.14, 0.78, 0.36, 0.85]
        else:
            model.geom_pos[gid] = [0.0, 0.0, -1.0]
            model.geom_rgba[gid] = [0.14, 0.78, 0.36, 0.0]
