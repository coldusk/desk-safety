"""desk_safety_ros 共享路径与工具函数。"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

import numpy as np


def ensure_project_on_path(explicit_root: str = "") -> Path:
    """将 desk-safety 项目根目录加入 sys.path，便于复用 safety/ 与 sim/ 模块。"""
    candidates = []
    if explicit_root:
        candidates.append(Path(explicit_root))
    env_root = os.environ.get("DESK_SAFETY_ROOT")
    if env_root:
        candidates.append(Path(env_root))
    # 沿当前文件向上查找包含 safety/core.py 的根目录
    for p in Path(__file__).resolve().parents:
        if (p / "safety" / "core.py").is_file():
            candidates.append(p)
            break
    candidates.append(Path("/home/hj/Documents/desk-safety1"))

    for root in candidates:
        if (root / "safety" / "core.py").is_file():
            s = str(root)
            if s not in sys.path:
                sys.path.insert(0, s)
            return root
    raise RuntimeError("找不到 desk-safety 项目根目录（未发现 safety/core.py）。请设置 DESK_SAFETY_ROOT。")


def rot_matrix_to_quat_xyzw(R: np.ndarray) -> tuple[float, float, float, float]:
    """3x3 旋转矩阵转 ROS 四元数 (x, y, z, w)。"""
    tr = float(R[0, 0] + R[1, 1] + R[2, 2])
    if tr > 0.0:
        S = math.sqrt(tr + 1.0) * 2.0
        w = 0.25 * S
        x = (R[2, 1] - R[1, 2]) / S
        y = (R[0, 2] - R[2, 0]) / S
        z = (R[1, 0] - R[0, 1]) / S
    elif R[0, 0] > R[1, 1] and R[0, 0] > R[2, 2]:
        S = math.sqrt(1.0 + R[0, 0] - R[1, 1] - R[2, 2]) * 2.0
        w = (R[2, 1] - R[1, 2]) / S
        x = 0.25 * S
        y = (R[0, 1] + R[1, 0]) / S
        z = (R[0, 2] + R[2, 0]) / S
    elif R[1, 1] > R[2, 2]:
        S = math.sqrt(1.0 + R[1, 1] - R[0, 0] - R[2, 2]) * 2.0
        w = (R[0, 2] - R[2, 0]) / S
        x = (R[0, 1] + R[1, 0]) / S
        y = 0.25 * S
        z = (R[1, 2] + R[2, 1]) / S
    else:
        S = math.sqrt(1.0 + R[2, 2] - R[0, 0] - R[1, 1]) * 2.0
        w = (R[1, 0] - R[0, 1]) / S
        x = (R[0, 2] + R[2, 0]) / S
        y = (R[1, 2] + R[2, 1]) / S
        z = 0.25 * S
    return (float(x), float(y), float(z), float(w))


def yaw_to_quat_xyzw(yaw_rad: float) -> tuple[float, float, float, float]:
    return (0.0, 0.0, math.sin(yaw_rad * 0.5), math.cos(yaw_rad * 0.5))
